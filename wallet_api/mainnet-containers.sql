-- Run after mainnet-operations.sql. Existing Telegram wallet fields stay intact.
set autoddl off;
create table wallet_wrap_requests (
  rid varchar(32) primary key, device_id varchar(32) not null references wallet_devices,
  wallet_id integer not null, grant_version integer not null, destination varchar(8) not null
    check(destination in ('local','remote')),
  recipient varchar(580) not null, expires_at bigint not null
);
create table wallet_containers (
  device_id varchar(32) not null references wallet_devices, wallet_id integer not null,
  grant_version integer not null, address_snapshot varchar(56) not null,
  destination varchar(8) not null, recipient varchar(580) not null,
  ciphertext varchar(512) not null, expires_at bigint,
  primary key(device_id,wallet_id)
);
grant insert,delete on wallet_wrap_requests to user MTL_WALLET_VIEW;
grant select,delete on wallet_containers to user MTL_WALLET_VIEW;
set term ^ ;
create trigger wallet_wrap_revoke for wallet_device_access active after update position 0 as
begin
 if (new.permission is distinct from old.permission or new.grant_version is distinct from old.grant_version) then
 begin
   delete from wallet_containers where device_id=old.device_id and wallet_id=old.wallet_id;
   delete from wallet_wrap_requests where device_id=old.device_id and wallet_id=old.wallet_id;
 end
end^
create trigger wallet_wrap_device for wallet_devices active after update position 0 as
begin
 if (new.revoked_at is not null) then
 begin
   delete from wallet_containers where device_id=old.device_id;
   delete from wallet_wrap_requests where device_id=old.device_id;
 end
end^
set term ; ^
grant delete,select on wallet_wrap_requests to trigger wallet_wrap_revoke;
grant delete,select on wallet_containers to trigger wallet_wrap_revoke;
grant delete,select on wallet_wrap_requests to trigger wallet_wrap_device;
grant delete,select on wallet_containers to trigger wallet_wrap_device;
grant select on wallet_wrap_requests to user MTL_WALLET_VIEW;
commit;
set autoddl off;
set term ^ ;
create trigger wallet_wrap_changed for mymtlwalletbot active after update position 1 as
begin
 if (old.wallet_crypto_v2 is distinct from new.wallet_crypto_v2 or
     old.user_id is distinct from new.user_id or old.public_key is distinct from new.public_key or
     old.free_wallet is distinct from new.free_wallet or old.need_delete is distinct from new.need_delete) then
 begin
   delete from wallet_containers where wallet_id=old.id;
   delete from wallet_wrap_requests where wallet_id=old.id;
 end
end^
set term ; ^
grant delete,select on wallet_wrap_requests to trigger wallet_wrap_changed;
grant delete,select on wallet_containers to trigger wallet_wrap_changed;
commit;
