#!/bin/bash
# Runs once, on the server's first boot. Log: /var/log/cloud-init-output.log
set -euxo pipefail

# Building the images needs more than 2 GB of memory at its peak.
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab

apt-get update
apt-get install -y docker.io docker-compose-v2 docker-buildx git
git clone --depth 1 https://github.com/UvaisSolanki/llm-relay.git /opt/llm-relay
cd /opt/llm-relay

# sslip.io turns an IP address into a hostname, which Caddy needs to get an HTTPS certificate.
TOKEN=$(curl -sX PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
IP=$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/public-ipv4)
echo "SITE=${IP//./-}.sslip.io" > .env

docker compose -f compose.yaml -f compose.prod.yaml up -d --build --wait
