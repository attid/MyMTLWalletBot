-- Run once after mainnet.sql as database owner. Bot runs as table owner.
set autoddl off;
set term ^ ;
execute block as
declare cname varchar(63);
begin
  select trim(rdb$constraint_name) from rdb$relation_constraints
  where rdb$relation_name='WALLET_DEVICE_ACCESS' and rdb$constraint_type='CHECK'
  into :cname;
  execute statement 'alter table wallet_device_access drop constraint "' || cname || '"';
end^
set term ; ^
alter table wallet_device_access add constraint wallet_permission
  check (permission in ('view','payment','pay_swap','inbox','revoked'));
create table wallet_sign_requests(
  request_id varchar(32) primary key, device_id varchar(32) not null references wallet_devices,
  wallet_id integer not null, tx_hash char(64) not null, grant_version integer not null,
  expires_at bigint not null
);
create table wallet_payments(
  request_id varchar(32) primary key references wallet_sign_requests,
  device_id varchar(32) not null, wallet_id integer not null, tx_hash char(64) not null unique,
  signed_at timestamp default current_timestamp
);
grant insert on wallet_sign_requests to user MTL_WALLET_VIEW;
grant select on wallet_payments to user MTL_WALLET_VIEW;
commit;
