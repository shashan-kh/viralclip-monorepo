# Deploy the backend on Oracle Cloud Always Free

Runs the FastAPI + Whisper + FFmpeg backend on a free Arm VM, behind HTTPS (Caddy +
Let's Encrypt), with jobs, clips and Whisper models kept on disk.

**Use it for uploaded videos.** YouTube blocks data-centre servers, Oracle included.
Don't add proxies or VPN tunnels to get around that: it can break the host's terms
and get the account closed.

## 1. Create the account
1. Sign up at <https://www.oracle.com/cloud/free/>. A card is needed for identity
   verification; Always Free resources are not charged.
2. Pick your **home region** carefully: it can't be changed, and free Arm capacity
   varies by region.

## 2. Create the VM
In the console: **Compute → Instances → Create instance**.
- **Image:** Canonical Ubuntu 24.04 (or 22.04).
- **Shape:** Ampere `VM.Standard.A1.Flex`. Choose CPUs and memory within your
  Always Free limit (check **Governance → Limits** or the Always Free page; reports
  say it was cut to 2 OCPU / 12 GB in 2026). 2 OCPU / 12 GB is plenty.
- **Networking:** keep "Assign a public IPv4 address" on.
- **SSH keys:** download the private key it generates (or paste your own public key).
- If you get **"Out of capacity"**, try another availability domain or try later.

## 3. Open ports 80 and 443 in Oracle's network
**Networking → Virtual cloud networks →** your VCN **→ Security Lists → Default →
Add Ingress Rules**: Source CIDR `0.0.0.0/0`, IP protocol TCP, destination port
`80`. Add a second rule for `443`.

## 4. Run the setup script
SSH in (`ssh -i <key-file> ubuntu@<public-ip>`), then:

```bash
curl -fsSL https://raw.githubusercontent.com/shashan-kh/viralclip-monorepo/main/deploy/oracle/setup.sh -o setup.sh
bash setup.sh
```

It installs Docker, opens the VM firewall, adds swap, clones the repo, asks for your
Gemini key (hidden), sets `DOMAIN` to `<your-ip>.sslip.io`, and starts the stack.
The first build takes several minutes. At the end it prints your backend URL.

Check it: `https://<ip-with-dashes>.sslip.io/health` should return `{"ok":true}`.

## 5. Point the website at it
Vercel → your project → **Settings → Environment Variables**: set
`NEXT_PUBLIC_API_URL` to `https://<ip-with-dashes>.sslip.io`, then **Redeploy**.

## Day to day
- **Update** after pushing to GitHub: run `bash setup.sh` again.
- **Logs:** `cd ~/viralclip-monorepo/deploy/oracle && sudo docker compose logs -f backend`
- **Change the Gemini key:** edit `deploy/oracle/.env`, then `sudo docker compose up -d`.
- **Disk:** uploads and clips build up in `deploy/oracle/data/`. Delete old job
  folders when space runs low.

## Idle reclamation
Oracle may reclaim Always Free VMs that stay almost idle for 7 days (95th-percentile
CPU under 20%). A low-traffic clipping app can hit that. Oracle's documented way out is
upgrading the account to Pay-As-You-Go: Always Free resources stay free, and reports say
those accounts aren't reclaimed. Set a budget alert if you do. Don't run fake CPU load
to dodge the check; that games their policy.
