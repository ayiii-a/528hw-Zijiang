#!/bin/bash
# HW8: the HW4 web server on two VMs in two zones of us-central1, behind an external passthrough
# Network Load Balancer with an HTTP health check, plus the HW4 service 2 (reporter) VM. One command:
#   bash hw8/deploy.sh
# Run it from the repository root in Cloud Shell, or on any machine with the gcloud CLI, logged in as an
# owner of the project. Each step first checks whether its resource exists, so it can safely be run again.
# The VMs clone the code from GitHub, so push code changes before running it.
set -euo pipefail

PROJECT=cs528-508221
REGION=us-central1
ZONES="us-central1-a us-central1-b"    # one web-server VM in each
BUCKET=528-zz-hw2                      # the HW2 bucket with pages/0.html ... pages/11999.html
TOPIC=forbidden-requests
SUBSCRIPTION=forbidden-requests-sub
WEB_SA=hw4-web-server@$PROJECT.iam.gserviceaccount.com
REPORTER_SA=hw4-reporter@$PROJECT.iam.gserviceaccount.com
HERE=$(cd "$(dirname "$0")" && pwd)
export CLOUDSDK_CORE_PROJECT=$PROJECT  # every gcloud command below uses this project

# IAM needs a few seconds before a new service account can be used in a policy
retry() { for _ in 1 2 3 4 5 6; do "$@" >/dev/null && return; sleep 10; done; return 1; }

gcloud services enable compute.googleapis.com iam.googleapis.com pubsub.googleapis.com logging.googleapis.com

# --- what the HW4 services need (same as hw4/deploy.sh): Pub/Sub, service accounts, least-privilege roles
gcloud pubsub topics describe "$TOPIC" >/dev/null 2>&1 || gcloud pubsub topics create "$TOPIC"
gcloud pubsub subscriptions describe "$SUBSCRIPTION" >/dev/null 2>&1 ||
    gcloud pubsub subscriptions create "$SUBSCRIPTION" --topic="$TOPIC"
for sa in "$WEB_SA" "$REPORTER_SA"; do
    gcloud iam service-accounts describe "$sa" >/dev/null 2>&1 ||
        gcloud iam service-accounts create "${sa%%@*}"
done
retry gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$WEB_SA" \
    --role=roles/storage.objectViewer --condition=None
retry gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$WEB_SA" \
    --role=roles/logging.logWriter --condition=None
retry gcloud pubsub topics add-iam-policy-binding "$TOPIC" --member="serviceAccount:$WEB_SA" \
    --role=roles/pubsub.publisher
retry gcloud pubsub subscriptions add-iam-policy-binding "$SUBSCRIPTION" --member="serviceAccount:$REPORTER_SA" \
    --role=roles/pubsub.subscriber

# --- firewall: a passthrough load balancer keeps the client's source IP, so port 80 is open to everyone;
# this also covers the health-check probers (35.191.0.0/16, 209.85.152.0/22, 209.85.204.0/22)
gcloud compute firewall-rules describe hw8-allow-http >/dev/null 2>&1 ||
    gcloud compute firewall-rules create hw8-allow-http --allow=tcp:80 --target-tags=hw8-web --source-ranges=0.0.0.0/0

create_vm() {   # name, zone, service account, startup script, extra flags
    local name=$1 zone=$2 sa=$3 script=$4
    shift 4
    if gcloud compute instances describe "$name" --zone="$zone" >/dev/null 2>&1; then
        echo "$name already exists, skipped"
    else
        gcloud compute instances create "$name" --zone="$zone" --machine-type=e2-micro \
            --image-family=debian-12 --image-project=debian-cloud \
            --service-account="$sa" --scopes=cloud-platform \
            --metadata-from-file=startup-script="$script" "$@"
    fi
}

# --- the two web servers, each in its own zone and its own unmanaged instance group (hw8-ig-a, hw8-ig-b)
for zone in $ZONES; do
    s=${zone##*-}                                         # a, b
    create_vm "hw8-web-$s" "$zone" "$WEB_SA" "$HERE/startup.sh" --tags=hw8-web
    if ! gcloud compute instance-groups unmanaged describe "hw8-ig-$s" --zone="$zone" >/dev/null 2>&1; then
        gcloud compute instance-groups unmanaged create "hw8-ig-$s" --zone="$zone"
        gcloud compute instance-groups unmanaged add-instances "hw8-ig-$s" --zone="$zone" --instances="hw8-web-$s"
    fi
done
# HW4 service 2, unchanged: prints the forbidden requests that the web servers publish
create_vm hw8-reporter us-central1-a "$REPORTER_SA" "$HERE/../hw4/service2/startup.sh"

# --- load balancer: health check -> regional backend service with both groups -> forwarding rule on a static IP
# A backend is marked down after 2 failed probes and up again after 2 good ones, probed every 2 s.
# (MSYS2_ARG_CONV_EXCL: Git Bash on Windows would otherwise turn /healthz into C:/Program Files/Git/healthz)
gcloud compute health-checks describe hw8-hc --region="$REGION" >/dev/null 2>&1 ||
    MSYS2_ARG_CONV_EXCL=--request-path gcloud compute health-checks create http hw8-hc --region="$REGION" --port=80 --request-path=/healthz \
        --check-interval=2s --timeout=1s --unhealthy-threshold=2 --healthy-threshold=2 --enable-logging
gcloud compute backend-services describe hw8-backend --region="$REGION" >/dev/null 2>&1 ||
    gcloud compute backend-services create hw8-backend --region="$REGION" --load-balancing-scheme=EXTERNAL \
        --protocol=TCP --health-checks=hw8-hc --health-checks-region="$REGION"
for zone in $ZONES; do
    s=${zone##*-}
    gcloud compute backend-services describe hw8-backend --region="$REGION" --format="value(backends[].group)" |
        grep -q "/hw8-ig-$s" ||
        gcloud compute backend-services add-backend hw8-backend --region="$REGION" \
            --instance-group="hw8-ig-$s" --instance-group-zone="$zone"
done
gcloud compute addresses describe hw8-lb-ip --region="$REGION" >/dev/null 2>&1 ||
    gcloud compute addresses create hw8-lb-ip --region="$REGION"
gcloud compute forwarding-rules describe hw8-lb-rule --region="$REGION" >/dev/null 2>&1 ||
    gcloud compute forwarding-rules create hw8-lb-rule --region="$REGION" --load-balancing-scheme=EXTERNAL \
        --ip-protocol=TCP --ports=80 --address=hw8-lb-ip \
        --backend-service=hw8-backend --backend-service-region="$REGION"

IP=$(gcloud compute addresses describe hw8-lb-ip --region="$REGION" --format="value(address)")
echo
echo "Done. The web servers start 1-2 minutes after the VMs are created."
echo "  load balancer:  http://$IP/pages/0.html"
echo "  backend health: gcloud compute backend-services get-health hw8-backend --region=$REGION"
echo "  client:         python hw8/client.py $IP"
