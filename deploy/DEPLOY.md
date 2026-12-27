# ABHINAVA 2K26 — Docker + AWS Deployment Guide

Single EC2 (`t3.small`, Ubuntu 24.04) running **Docker Compose (`portal` + `caddy:2-alpine`)** with automatic Let's Encrypt HTTPS, persistent encrypted EBS storage for SQLite, and encrypted private S3 backups.

## 1. Provision AWS infrastructure

Deploy [aws-ec2.yaml](aws-ec2.yaml) in **`ap-south-2` (Hyderabad)** (closest region to Bhimavaram):

```powershell
# Find default VPC and a public subnet in ap-south-2
aws ec2 describe-vpcs --region ap-south-2 --filters Name=isDefault,Values=true --query "Vpcs[0].VpcId" --output text
aws ec2 describe-subnets --region ap-south-2 --filters Name=vpc-id,Values=<VPC_ID> --query "Subnets[0].SubnetId" --output text

# Deploy stack
aws cloudformation deploy `
  --region ap-south-2 `
  --stack-name abhinava26-attendance `
  --template-file deploy/aws-ec2.yaml `
  --capabilities CAPABILITY_IAM `
  --parameter-overrides VpcId=<VPC_ID> SubnetId=<SUBNET_ID>
```

Check stack outputs: `InstanceId`, `PublicIp`, `BackupBucketName`, `SecurityGroupId`.

## 2. Prepare HTTPS domain

- **Immediate (no cPanel needed):** Replace dots in `PublicIp` with dashes and append `.sslip.io`.  
  Example: `18.60.10.20` → `DOMAIN=18-60-10-20.sslip.io`
- **Later via cPanel (`iste.vishnu.edu.in`):** Add an **`A` record** pointing `abhinava.iste.vishnu.edu.in` → `<PublicIp>` (subdomain, **not** a sub-path). Once propagated, update `DOMAIN=abhinava.iste.vishnu.edu.in` and re-run step 4.

## 3. (Optional) Copy existing `event.sqlite` from the juniors' PC

1. Ask the juniors to **stop `Start Event.cmd` (`Ctrl+C`)** before zipping so SQLite flushes cleanly.
2. Receive the zip **privately** (never commit it to GitHub).
3. Extract `event.sqlite` (and `-wal`/`-shm` if present), copy to `/opt/abhinava/data/` on EC2, and set ownership to UID `1000`:
   ```bash
   sudo chown -R 1000:1000 /opt/abhinava/data
   sudo chmod 600 /opt/abhinava/data/event.sqlite*
   ```
4. If starting fresh (no existing DB), skip this step — the first admin password prints once in `docker compose logs portal`.

## 4. Upload app and start containers on EC2

Extract the repo into `/opt/abhinava/app` (excluding `lib/`, `tests/`, `.git/`, and any local data), then:

```bash
cd /opt/abhinava/app
DOMAIN=<YOUR_DOMAIN> docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml logs -f portal
```

Verify from outside:
- `https://<YOUR_DOMAIN>/health` → `{"ok": true, ...}`
- Open on a real phone, test login + camera QR scan.

## 5. Enable automated S3 SQLite backups (every 30 min)

```bash
sudo cp /opt/abhinava/app/deploy/backup-sqlite.sh /usr/local/bin/abhinava-backup
sudo chmod +x /usr/local/bin/abhinava-backup
echo "*/30 * * * * root set -a && . /etc/abhinava-backup.env && set +a && /usr/local/bin/abhinava-backup >> /var/log/abhinava-backup.log 2>&1" \
  | sudo tee /etc/cron.d/abhinava-backup
```

Run once manually to confirm upload succeeds:
```bash
sudo bash -c 'set -a && . /etc/abhinava-backup.env && set +a && /usr/local/bin/abhinava-backup'
```

## 6. Post-event teardown (after 31 Dec 2026)

1. Export final `Attendance.xlsx` from Admin Dashboard.
2. Run `/usr/local/bin/abhinava-backup` one last time.
3. Delete the CloudFormation stack (`aws cloudformation delete-stack --region ap-south-2 --stack-name abhinava26-attendance`). The S3 backup bucket and EBS volume are retained (`DeletionPolicy: Retain` / `DeleteOnTermination: false`).
