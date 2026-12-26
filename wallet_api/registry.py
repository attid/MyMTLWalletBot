"""Disposable Testnet Firebird schema. No production DSN or private wallet fields."""

from contextlib import contextmanager
from pathlib import Path

import firebirdsql
from fastapi import HTTPException

SCHEMA = {
    "MYMTLWALLETBOT": "id integer primary key,user_id bigint, public_key varchar(56),need_delete smallint default 0, free_wallet smallint, use_pin smallint",
    "WALLET_DEVICES": "device_id varchar(32) primary key,owner_id bigint,thumbprint char(64) unique,public_key varchar(128),label varchar(80),network varchar(12),epoch integer default 1,revoked_at timestamp",
    "WALLET_DEVICE_CREDENTIALS": "device_id varchar(32) references wallet_devices,credential_hash char(64) primary key,credential_id blob sub_type text,credential_key blob sub_type text,sign_count bigint",
    "WALLET_DEVICE_ACCESS": "device_id varchar(32) references wallet_devices,wallet_id integer references mymtlwalletbot,address_snapshot varchar(56),permission varchar(12),grant_version integer default 1,primary key(device_id,wallet_id)",
    "WALLET_REQUESTS": "request_id varchar(32) primary key,device_id varchar(32),consumed_at timestamp default current_timestamp",
    "WALLET_SECURITY_EVENTS": "device_id varchar(32),owner_id bigint,event_name varchar(32),created_at timestamp default current_timestamp",
}


@contextmanager
def transaction():
    db = firebirdsql.connect(
        host="firebird",
        database="/var/lib/firebird/data/wallet_testnet.fdb",
        user="SYSDBA",
        password=Path("/run/secrets/db_password").read_text().strip(),
        charset="UTF8",
    )
    try:
        yield db.cursor()
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def initialize():
    for table, columns in SCHEMA.items():
        with transaction() as cur:
            cur.execute(
                "select 1 from rdb$relations where rdb$relation_name=?", (table,)
            )
            if not cur.fetchone():
                cur.execute(f"create table {table} ({columns})")


def wallets(cur, owner, lock=False):
    cur.execute(
        "select id,public_key,free_wallet,use_pin from mymtlwalletbot where user_id=? and need_delete=0"
        + (" with lock" if lock else ""),
        (owner,),
    )
    return {
        str(i): {
            "address": a,
            "kind": "просмотр" if pin == 10 else "бесплатный" if free else "платный",
        }
        for i, a, free, pin in cur.fetchall()
        if a and a.startswith("G") and len(a) == 56
    }


def commit_grants(rid, device, record, cred):
    with transaction() as cur:
        owner = record["owner"]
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
                "testnet",
            ),
        )
        cur.execute(
            "insert into wallet_device_credentials(device_id,credential_hash,credential_id,credential_key,sign_count) values(?,?,?,?,?)",
            (device, *cred),
        )
        for i, v in record["selected"].items():
            cur.execute(
                "insert into wallet_device_access(device_id,wallet_id,address_snapshot,permission) values(?,?,?,?)",
                (device, int(i), v["address"], "view"),
            )
        cur.execute(
            "insert into wallet_security_events(device_id,owner_id,event_name) values(?,?,?)",
            (device, owner, "linked"),
        )
