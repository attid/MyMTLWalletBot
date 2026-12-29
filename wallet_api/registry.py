"""Testnet sandbox or restricted Mainnet view. Never initialize production tables."""

import os
from contextlib import contextmanager
from pathlib import Path

import firebirdsql
from fastapi import HTTPException
from stellar_sdk import Keypair

import diagnostics as diag
from web_origin import MAINNET, NETWORK, operations_enabled

WALLETS = "wallet_public_accounts" if MAINNET else "mymtlwalletbot"

SCHEMA = {
    "WALLET_BACKUP_ACCESS": "device_id varchar(32),wallet_id integer,primary key(device_id,wallet_id)",
    "WALLET_BACKUPS": "copy_id varchar(22) primary key, owner_id bigint not null, address_snapshot varchar(56) not null, credential_hash char(64) unique, credential_key varchar(2048), sign_count bigint, payload varchar(1024)",
    "WALLET_PAYMENTS": "request_id varchar(32) primary key, device_id varchar(32), wallet_id integer, tx_hash char(64) unique, signed_at timestamp default current_timestamp",
    "WALLET_OWNERS": "owner_id bigint primary key, epoch integer not null",
    "MYMTLWALLETBOT": "id integer primary key,user_id bigint, public_key varchar(56),need_delete smallint default 0, free_wallet smallint, use_pin smallint",
    "WALLET_DEVICES": "device_id varchar(32) primary key,owner_id bigint,thumbprint char(64) unique,public_key varchar(128),label varchar(80),network varchar(12),epoch integer default 1,revoked_at timestamp",
    "WALLET_DEVICE_INFO": "device_id varchar(32) primary key references wallet_devices, can_manage smallint default 0, created_at timestamp default current_timestamp, last_login timestamp",
    "WALLET_DEVICE_CREDENTIALS": "device_id varchar(32) references wallet_devices,credential_hash char(64) primary key,credential_id blob sub_type text,credential_key blob sub_type text,sign_count bigint",
    "WALLET_DEVICE_ACCESS": "device_id varchar(32) references wallet_devices,wallet_id integer references mymtlwalletbot,address_snapshot varchar(56),permission varchar(12),grant_version integer default 1,primary key(device_id,wallet_id)",
    "WALLET_REQUESTS": "request_id varchar(32) primary key,device_id varchar(32),consumed_at timestamp default current_timestamp",
    "WALLET_SECURITY_EVENTS": "device_id varchar(32),owner_id bigint,event_name varchar(32),created_at timestamp default current_timestamp",
}


@contextmanager
def transaction():
    diag.event("db.connect", level=10)
    db = firebirdsql.connect(
        host=os.environ["WALLET_DB_HOST"] if MAINNET else "firebird",
        port=int(os.getenv("WALLET_DB_PORT", "3050")) if MAINNET else 3050,
        database=os.environ["WALLET_DB_NAME"]
        if MAINNET
        else "/var/lib/firebird/data/wallet_testnet.fdb",
        user="MTL_WALLET_VIEW" if MAINNET else "SYSDBA",
        password=Path("/run/secrets/db_password").read_text().strip(),
        charset="UTF8",
    )
    try:
        yield db.cursor()
        db.commit()
        diag.event("db.committed", level=10)
    except Exception as exc:
        diag.event(
            "db.rollback", error=exc, level=30 if isinstance(exc, HTTPException) else 40
        )
        db.rollback()
        raise
    finally:
        db.close()


def initialize():
    if MAINNET:
        with transaction() as cur:
            cur.execute("select id, wallet_label from wallet_public_accounts where 1=0")
            cur.execute(
                "select device_id from wallet_devices where network=? rows 1",
                (NETWORK,),
            )
        return
    for table, columns in SCHEMA.items():
        with transaction() as cur:
            cur.execute(
                "select 1 from rdb$relations where rdb$relation_name=?", (table,)
            )
            if not cur.fetchone():
                cur.execute(f"create table {table} ({columns})")


def signer_addresses():
    # None selects Mainnet database authorization. Empty tuple disables signing.
    if MAINNET:
        return None if operations_enabled() else ()
    raw = os.getenv("TESTNET_SIGNER")
    if not raw:
        return ()
    addresses = tuple(Keypair.from_public_key(a).public_key for a in raw.split(","))
    if len(set(addresses)) != len(addresses):
        raise ValueError("Duplicate signer")
    return addresses


def wallets(cur, owner, lock=False):
    cur.execute(
        f"select id,public_key,free_wallet,use_pin from {WALLETS} where user_id=? and need_delete=0"
        + (" with lock" if lock and not MAINNET else ""),
        (owner,),
    )
    rows = cur.fetchall()
    signers = signer_addresses()
    if signers != ():
        from free_wallet_rules import FREE_WALLET_LIMIT

        if sum(free == 1 for _, _, free, _ in rows) > FREE_WALLET_LIMIT:
            signers = ()
    return {
        str(i): {
            "address": a,
            "inbox": (not MAINNET or operations_enabled())
            and free == 0
            and (MAINNET or pin == 10),
            "backup": not MAINNET and free == 0 and pin == 10,
            "payment": free == 1 and pin == 0 and (signers is None or a in signers),
            "kind": "просмотр" if pin == 10 else "бесплатный" if free else "платный",
        }
        for i, a, free, pin in rows
        if a and a.startswith("G") and len(a) == 56
    }


def commit_grants(rid, device, record, cred):
    with transaction() as cur:
        owner = record["owner"]
        if owner_epoch(cur, owner) != record.get("owner_epoch"):
            raise HTTPException(409)
        live = wallets(cur, owner, True)
        if any(live.get(i) != v for i, v in record["selected"].items()):
            raise HTTPException(409)
        cur.execute(
            "insert into wallet_requests(request_id,device_id) values(?,?)",
            (rid, device),
        )
        cur.execute(
            "insert into wallet_devices(device_id,owner_id,thumbprint,public_key,label,network) values(?,?,?,?,?,?)",
            (
                device,
                owner,
                record["fingerprint"],
                record["key"],
                record["label"],
                NETWORK,
            ),
        )
        cur.execute(
            "insert into wallet_device_credentials(device_id,credential_hash,credential_id,credential_key,sign_count) values(?,?,?,?,?)",
            (device, *cred),
        )
        cur.execute(
            "insert into wallet_device_info(device_id,can_manage) values(?,?)",
            (device, int(record.get("manage_devices", False))),
        )
        for i, v in record["selected"].items():
            if i in record.get("backup_ids", []):
                cur.execute(
                    "insert into wallet_backup_access(device_id,wallet_id) values(?,?)",
                    (device, int(i)),
                )
            cur.execute(
                "insert into wallet_device_access(device_id,wallet_id,address_snapshot,permission) values(?,?,?,?)",
                (
                    device,
                    int(i),
                    v["address"],
                    record["permissions"][i]
                    if i in record.get("permissions", {})
                    else ("pay_swap" if record.get("swap") else "payment")
                    if record.get("payment") and v["payment"]
                    else "inbox"
                    if record.get("inbox") and v["inbox"]
                    else "view",
                ),
            )
        cur.execute(
            "insert into wallet_security_events(device_id,owner_id,event_name) values(?,?,?)",
            (device, owner, "linked"),
        )


def owner_epoch(cur, owner):
    cur.execute("select epoch from wallet_owners where owner_id=? with lock", (owner,))
    row = cur.fetchone()
    if row:
        return row[0]
    cur.execute("insert into wallet_owners(owner_id,epoch) values(?,1)", (owner,))
    return 1


def manage(owner, action, device, ids):
    with transaction() as cur:
        owner_epoch(cur, owner)
        return manage_locked(cur, owner, action, device, ids)


def manage_locked(cur, owner, action, device, ids):
    cur.execute(
        """select d.device_id,d.label,d.thumbprint,g.wallet_id,g.address_snapshot
       from wallet_devices d left join wallet_device_access g on
       d.device_id=g.device_id and g.permission in ('view','payment','inbox','pay_swap')
       where d.owner_id=? and d.network=? and d.revoked_at is null
       order by d.device_id,g.wallet_id""",
        (owner, NETWORK),
    )
    devices = {}
    for key, label, thumb, wallet, address in cur.fetchall():
        item = devices.setdefault(
            key, {"label": label, "fingerprint": thumb[:12], "grants": {}}
        )
        if wallet is not None:
            item["grants"][str(wallet)] = address
    if action == "devices":
        return {"devices": devices}
    if action != "revoke_all" and device not in devices:
        raise HTTPException(404)
    if action == "revoke_grant":
        if len(ids) != 1 or ids[0] not in devices[device]["grants"]:
            raise HTTPException(404)
        cur.execute(
            """update wallet_device_access set permission='revoked',
            grant_version=grant_version+1 where device_id=? and wallet_id=?""",
            (device, int(ids[0])),
        )
    else:
        targets = (
            [k for k in devices if action != "revoke_others" or k != device]
            if action in ("revoke_all", "revoke_others")
            else [device]
        )
        for key in targets:
            cur.execute(
                """update wallet_devices set revoked_at=current_timestamp,
                epoch=epoch+1 where device_id=? and owner_id=?""",
                (key, owner),
            )
            cur.execute(
                """update wallet_device_access set permission='revoked',
                grant_version=grant_version+1 where device_id=? and permission in ('view','payment','inbox','pay_swap')""",
                (key,),
            )
    # Invalidate pending approvals in the same transaction as the revocation.
    cur.execute("update wallet_owners set epoch=epoch+1 where owner_id=?", (owner,))
    cur.execute(
        "insert into wallet_security_events(device_id,owner_id,event_name) values(?,?,?)",
        (None if action == "revoke_all" else device, owner, action),
    )
    return {"state": "revoked"}
