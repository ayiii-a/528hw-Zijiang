# CS528 HW8 – Two Web Servers behind a Network Load Balancer

The HW4 web server (service 1) runs on two VMs in two zones of one region, behind an external passthrough
Network Load Balancer with an HTTP health check. Every response carries the zone of the VM that served it in
the header `X-Server-Zone`. A client sends the requests of the HW3 client once per second and prints that
header. Stopping the server on one VM shows how fast the load balancer moves all traffic to the other one,
and starting it again shows how fast it is used again. HW4 service 2 (the reporter) runs unchanged on a
third VM.

## Overview

| Item | Value |
|---|---|
| GCP project / region | `cs528-508221` / `us-central1` |
| Web servers | VMs `hw8-web-a` (`us-central1-a`) and `hw8-web-b` (`us-central1-b`), e2-micro, Debian 12, systemd service `hw8-web`, port 80, service account `hw4-web-server` |
| Instance groups | unmanaged, `hw8-ig-a` (holds `hw8-web-a`) and `hw8-ig-b` (holds `hw8-web-b`) |
| Health check | `hw8-hc`, regional HTTP, `GET /healthz` on port 80, every 2 s, timeout 1 s, unhealthy after 2 failures, healthy after 2 successes, logging on |
| Backend service | `hw8-backend`, regional, `EXTERNAL`, TCP, both instance groups |
| Frontend | static IP `hw8-lb-ip` (`136.65.108.113` in this deployment), forwarding rule `hw8-lb-rule`, TCP port 80 |
| Firewall | `hw8-allow-http`: tcp:80 from `0.0.0.0/0` to network tag `hw8-web` |
| Reporter | VM `hw8-reporter` (`us-central1-a`), HW4 service 2, service account `hw4-reporter` |
| From HW2/HW4 | bucket `gs://528-zz-hw2` (`pages/0.html` … `pages/11999.html`), Pub/Sub topic `forbidden-requests` and subscription `forbidden-requests-sub`, both service accounts |

```
 client.py: 1 request/s, a new TCP connection each
      │  GET 528-zz-hw2/pages/<n>.html   X-country, X-client-IP, X-gender, X-age, X-income, X-time
      ▼  http://136.65.108.113  (forwarding rule hw8-lb-rule, port 80)
 ┌────────────────────────────────────┐        health check hw8-hc
 │ backend service hw8-backend (TCP)  │ ◄───── GET /healthz every 2 s on each VM
 └────────────────────────────────────┘
      │ hw8-ig-a                          │ hw8-ig-b
      ▼                                   ▼
 VM hw8-web-a  us-central1-a         VM hw8-web-b  us-central1-b
 X-Server-Zone: us-central1-a        X-Server-Zone: us-central1-b
      │  files from gs://528-zz-hw2; forbidden country → 400 + Pub/Sub forbidden-requests
      ▼
 VM hw8-reporter (HW4 service 2) prints the forbidden requests
```

## Results

**Requests per backend VM** (both healthy, 300 requests, one per second; [`ratio.csv`](ratio.csv)):

| Zone | VM | Requests | Share |
|---|---|---|---|
| us-central1-a | hw8-web-a | 153 | 51.0 % |
| us-central1-b | hw8-web-b | 147 | 49.0 % |

All 300 were answered (286 × 200, 14 × 400 for forbidden countries). The load balancer hashes each new
connection's addresses and ports, so with a new source port per request the split is close to 50/50.

**Failover and recovery** (server on `hw8-web-a` stopped with `systemctl stop`, later started again).
Client in Cloud Shell, times from the client, the VM journal and the health-check log:

| | Run 1 | Run 2 |
|---|---|---|
| stop → health check marks `hw8-ig-a` UNHEALTHY | 4.9 s | 5.3 s |
| stop → last failed request (all traffic on `hw8-web-b`) | ≈ 24 s | 30.1 s |
| start → health check marks `hw8-ig-a` HEALTHY | 6.7 s | 4.9 s |
| start → first response from `us-central1-a` | ≈ 23 s | 22.1 s |

Run 1 was a test run with the client on Windows (times corrected for the PC clock, −0.99 s). In run 2,
12 of the 31 requests sent between the stop and the last error failed with `ConnectionRefusedError`; the rest
went to `hw8-web-b`. The health check reacts in about 5 s; the load balancer follows 15–25 s later, most
likely the time the new health state needs to reach its forwarding plane.

## 1. Deploy

### With one command

In Cloud Shell, from the repository root (the VMs clone the code from GitHub, so push changes first):

```bash
bash hw8/deploy.sh
```

Each step checks whether its resource exists, so the script can be run again. It also sets up the HW4
prerequisites (topic, subscription, service accounts and their roles) if they are missing. About two minutes
after it finishes the web servers are up:

```bash
gcloud compute backend-services get-health hw8-backend --region=us-central1
```

### Step by step

The same as `deploy.sh`, one command at a time:

```bash
gcloud compute firewall-rules create hw8-allow-http --allow=tcp:80 --target-tags=hw8-web --source-ranges=0.0.0.0/0
gcloud compute instances create hw8-web-a --zone=us-central1-a --machine-type=e2-micro \
    --image-family=debian-12 --image-project=debian-cloud --tags=hw8-web \
    --service-account=hw4-web-server@cs528-508221.iam.gserviceaccount.com --scopes=cloud-platform \
    --metadata-from-file=startup-script=hw8/startup.sh
gcloud compute instances create hw8-web-b --zone=us-central1-b --machine-type=e2-micro \
    --image-family=debian-12 --image-project=debian-cloud --tags=hw8-web \
    --service-account=hw4-web-server@cs528-508221.iam.gserviceaccount.com --scopes=cloud-platform \
    --metadata-from-file=startup-script=hw8/startup.sh
gcloud compute instance-groups unmanaged create hw8-ig-a --zone=us-central1-a
gcloud compute instance-groups unmanaged add-instances hw8-ig-a --zone=us-central1-a --instances=hw8-web-a
gcloud compute instance-groups unmanaged create hw8-ig-b --zone=us-central1-b
gcloud compute instance-groups unmanaged add-instances hw8-ig-b --zone=us-central1-b --instances=hw8-web-b
gcloud compute instances create hw8-reporter --zone=us-central1-a --machine-type=e2-micro \
    --image-family=debian-12 --image-project=debian-cloud \
    --service-account=hw4-reporter@cs528-508221.iam.gserviceaccount.com --scopes=cloud-platform \
    --metadata-from-file=startup-script=hw4/service2/startup.sh
gcloud compute health-checks create http hw8-hc --region=us-central1 --port=80 --request-path=/healthz \
    --check-interval=2s --timeout=1s --unhealthy-threshold=2 --healthy-threshold=2 --enable-logging
gcloud compute backend-services create hw8-backend --region=us-central1 --load-balancing-scheme=EXTERNAL \
    --protocol=TCP --health-checks=hw8-hc --health-checks-region=us-central1
gcloud compute backend-services add-backend hw8-backend --region=us-central1 \
    --instance-group=hw8-ig-a --instance-group-zone=us-central1-a
gcloud compute backend-services add-backend hw8-backend --region=us-central1 \
    --instance-group=hw8-ig-b --instance-group-zone=us-central1-b
gcloud compute addresses create hw8-lb-ip --region=us-central1
gcloud compute forwarding-rules create hw8-lb-rule --region=us-central1 --load-balancing-scheme=EXTERNAL \
    --ip-protocol=TCP --ports=80 --address=hw8-lb-ip --backend-service=hw8-backend --backend-service-region=us-central1
gcloud compute addresses describe hw8-lb-ip --region=us-central1 --format="value(address)"
```

Notes:

- A passthrough load balancer does not proxy: packets reach the VMs with the client's source IP, so port 80
  is open to `0.0.0.0/0`. That also admits the health-check probers (35.191.0.0/16, 209.85.152.0/22,
  209.85.204.0/22).
- A backend service takes instance groups, so each VM sits in an unmanaged group of its own zone.
- `startup.sh` clones this repository to `/opt/hw`, installs the Python packages in a venv and runs
  `hw8/server.py` as the systemd service `hw8-web` (`Restart=always`).

## 2. Server change (`server.py`)

`server.py` is `hw4/service1/server.py` with two additions
(`git diff --no-index hw4/service1/server.py hw8/server.py`):

- At start-up it reads the VM's zone from the metadata server
  (`http://metadata.google.internal/computeMetadata/v1/instance/zone`, header `Metadata-Flavor: Google`,
  answer `projects/<number>/zones/us-central1-a`) and sends it in the header `X-Server-Zone` with every
  response (200, 400, 404, 501).
- `GET /healthz` returns 200 `ok` without reading the bucket, for the health check. These probes are not
  logged.

Everything else is HW4: GET or POST a file of the bucket, 404 for missing files, 501 for other methods,
400 + Pub/Sub message for export-restricted countries, Cloud Logging (log `hw8-file-server`).

```bash
curl -s -D - -o /dev/null http://136.65.108.113/528-zz-hw2/pages/7.html
```

## 3. Client (`client.py`)

Standard library only. It sends what the provided HW3 `http-client` sends (captured with a local server
that printed each request): `GET <bucket>/<webdir>/<n>.html` without a leading slash, `n` random in
`0 … index`, and the headers `X-country` (197 countries), `X-client-IP`, `X-gender`, `X-age`, `X-income`
and `X-time` with values from the same lists.

```bash
python3 hw8/client.py 136.65.108.113 -n 300 --csv ratio.csv     # 300 requests, then a summary
python3 hw8/client.py 136.65.108.113 --csv failover.csv         # until Ctrl+C
```

| Option | Default | Meaning |
|---|---|---|
| `host` | – | load balancer IP |
| `-p` | 80 | port |
| `-b` / `-w` / `-i` | `528-zz-hw2` / `pages` / 11999 | bucket, web directory, largest file index |
| `-n` | 0 | number of requests, 0 = until Ctrl+C |
| `--interval` | 1 | seconds between requests |
| `-t` | 2 | timeout in seconds |
| `-r` | 1 | random seed |
| `--csv` | – | also write every request to this file |

One line per request (UTC time, sequence number, status or `ERROR`, zone, latency, path or error type).
Every request uses a new TCP connection, so the load balancer chooses a backend for each one. The summary
at the end lists the answers per zone, the status codes, the error periods (errors less than 3 s apart
form one period) and every stretch of more than 10 s in which a zone answered nothing.

## 4. Measuring failover and recovery (Cloud Shell, two tabs)

Cloud Shell's clock is synchronised like the VMs', so all timestamps can be compared directly.

```bash
# tab 2, once: create the SSH key and check that the server runs
gcloud compute ssh hw8-web-a --zone=us-central1-a --command="systemctl status hw8-web --no-pager"
# tab 1: the client, left running
python3 hw8/client.py 136.65.108.113 --csv hw8/failover.csv
# tab 2: stop the server (systemctl stop, because Restart=always would restart a killed process)
gcloud compute ssh hw8-web-a --zone=us-central1-a --command="sudo systemctl stop hw8-web"
# tab 2, after about a minute with only us-central1-b answering: start it again
gcloud compute ssh hw8-web-a --zone=us-central1-a --command="sudo systemctl start hw8-web"
# tab 1, a minute after us-central1-a is back: Ctrl+C for the summary
# tab 2: exact times of stop/start, and the health-state changes seen by the load balancer
gcloud compute ssh hw8-web-a --zone=us-central1-a --command="sudo journalctl -u hw8-web -o short-iso-precise --no-pager | grep -E 'Stopp|Started|serving'"
gcloud logging read 'logName="projects/cs528-508221/logs/compute.googleapis.com%2Fhealthchecks"' --freshness=30m \
    --format="table(timestamp,resource.labels.instance_group_name,jsonPayload.healthCheckProbeResult.previousHealthState,jsonPayload.healthCheckProbeResult.healthState)"
```

## 5. Local test

```bash
python hw8/local_test.py
```

Runs on any machine without Google Cloud: the Google libraries are replaced by stubs with a fake bucket. It
checks the status codes and the `X-Server-Zone` header of every response (including `/healthz`), then runs
the client against the server, stops the server for 3 s and checks that the client reports the outage and
gets answers again afterwards.

## 6. Cleanup

```bash
bash hw8/cleanup.sh
```

Deletes the forwarding rule, IP, backend service, health check, instance groups, the three VMs and the
firewall rule. The HW4 service accounts, topic, subscription and the bucket are kept.

## Files

| File | Purpose |
|---|---|
| `server.py` | web server: HW4 service 1 + `X-Server-Zone` + `/healthz` |
| `startup.sh` | startup script of the web-server VMs (systemd service `hw8-web`) |
| `client.py` | client: HW3 requests once per second, prints the zone, summary |
| `deploy.sh` | creates everything (VMs, instance groups, health check, load balancer, firewall, reporter) |
| `cleanup.sh` | deletes everything `deploy.sh` created |
| `local_test.py` | local test of server and client |
| `ratio.csv` | the 300-request run used for the ratio |
