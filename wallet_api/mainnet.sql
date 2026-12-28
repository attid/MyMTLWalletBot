-- Firebird 4/5. Run once as DB owner with isql -b after provisioning MTL_WALLET_VIEW.
-- This service account must have no direct access to the bot tables.
set autoddl off;
create view wallet_public_accounts as
select w.id, w.user_id, w.public_key, w.need_delete, w.free_wallet, w.use_pin,
  (select first 1 b.name from mymtlwalletbot_book b
   where b.user_id=w.user_id and b.address=w.public_key order by b.id) as wallet_label
from mymtlwalletbot w where w.need_delete=0;

create table wallet_owners(owner_id bigint primary key, epoch integer not null);
create table wallet_devices(
  device_id varchar(32) primary key, owner_id bigint not null references wallet_owners,
  thumbprint char(64) unique, public_key varchar(128), label varchar(80) character set utf8,
  network varchar(12) not null check (network='mainnet'),
  epoch integer default 1, revoked_at timestamp
);
create table wallet_device_info(
  device_id varchar(32) primary key references wallet_devices,
  can_manage smallint default 0, created_at timestamp default current_timestamp, last_login timestamp
);
create table wallet_device_credentials(
  device_id varchar(32) unique references wallet_devices, credential_hash char(64) primary key,
  credential_id blob sub_type text, credential_key blob sub_type text, sign_count bigint
);
create table wallet_device_access(
  device_id varchar(32) references wallet_devices, wallet_id integer,
  address_snapshot varchar(56) not null,
  permission varchar(12) not null check (permission in ('view','revoked')),
  grant_version integer default 1, primary key(device_id,wallet_id)
);
create table wallet_requests(
  request_id varchar(32) primary key, device_id varchar(32), consumed_at timestamp default current_timestamp
);
create table wallet_security_events(
  device_id varchar(32), owner_id bigint, event_name varchar(32), created_at timestamp default current_timestamp
);
-- Empty relation for the shared grant query. No backup writes allowed.
create view wallet_backup_access as select device_id,wallet_id from wallet_device_access where 1=0;
grant select on wallet_public_accounts to user MTL_WALLET_VIEW;
grant select on wallet_backup_access to user MTL_WALLET_VIEW;
grant select, insert, update(epoch) on wallet_owners to user MTL_WALLET_VIEW;
grant select, insert, update(epoch,revoked_at) on wallet_devices to user MTL_WALLET_VIEW;
grant select, insert, update(last_login) on wallet_device_info to user MTL_WALLET_VIEW;
grant select, insert, update(sign_count) on wallet_device_credentials to user MTL_WALLET_VIEW;
grant select, insert, update(permission,grant_version) on wallet_device_access to user MTL_WALLET_VIEW;
grant insert on wallet_requests to user MTL_WALLET_VIEW;
grant insert on wallet_security_events to user MTL_WALLET_VIEW;

-- Invalidate linked devices and unfinished approvals in the password transaction.
set term ^ ;
create trigger wallet_revoke_password for mymtlwalletbot
active after update position 0
as
begin
  if (old.use_pin is distinct from new.use_pin or
      old.secret_key is distinct from new.secret_key) then
  begin
    update wallet_owners set epoch=epoch+1 where owner_id=old.user_id;
    if (row_count > 0) then
    begin
      update wallet_devices set epoch=epoch+1, revoked_at=current_timestamp
        where owner_id=old.user_id and revoked_at is null;
      update wallet_device_access set permission='revoked',grant_version=grant_version+1
        where permission='view' and device_id in
          (select device_id from wallet_devices where owner_id=old.user_id);
      insert into wallet_security_events(owner_id,event_name)
        values(old.user_id,'password_changed');
    end
  end
end^
set term ; ^
grant select, update on wallet_owners to trigger wallet_revoke_password;
grant select, update on wallet_devices to trigger wallet_revoke_password;
grant select, update on wallet_device_access to trigger wallet_revoke_password;
grant insert on wallet_security_events to trigger wallet_revoke_password;
commit;
