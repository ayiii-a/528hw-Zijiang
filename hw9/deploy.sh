#!/bin/bash
# HW9: the HW4 web server in a container on GKE, and the HW4 service 2 (reporter) on a VM. One command:
#   bash hw9/deploy.sh
# Run it in Cloud Shell from the repository root (it needs gcloud, kubectl and the hw9 folder), logged in as an
# owner of the project. Each step first checks whether its resource exists, so it can safely be run again.
# No Kubernetes YAML file is written: kubectl generates the deployment, sed adds the Kubernetes service account
# (the pods' identity) to it, and the result is piped straight into kubectl apply.
set -euo pipefail

PROJECT=cs528-508221
REGION=us-central1
ZONE=us-central1-a
CLUSTER=hw9-cluster
IMAGE=$REGION-docker.pkg.dev/$PROJECT/hw9/web:v1
BUCKET=528-zz-hw2                      # the HW2 bucket with pages/0.html ... pages/11999.html
TOPIC=forbidden-requests
SUBSCRIPTION=forbidden-requests-sub
WEB_SA=hw4-web-server@$PROJECT.iam.gserviceaccount.com      # Google identity of the web server pods
REPORTER_SA=hw4-reporter@$PROJECT.iam.gserviceaccount.com
KSA=hw9-ksa                                                 # Kubernetes service account of the pods
HERE=$(cd "$(dirname "$0")" && pwd)
export CLOUDSDK_CORE_PROJECT=$PROJECT  # every gcloud command below uses this project

# IAM needs a few seconds before a new service account can be used in a policy
retry() { for _ in 1 2 3 4 5 6; do "$@" >/dev/null && return; sleep 10; done; return 1; }

gcloud services enable container.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com \
    compute.googleapis.com iam.googleapis.com pubsub.googleapis.com logging.googleapis.com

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

# --- 1. container image: Cloud Build builds hw9/Dockerfile and stores the image in Artifact Registry
gcloud artifacts repositories describe hw9 --location="$REGION" >/dev/null 2>&1 ||
    gcloud artifacts repositories create hw9 --repository-format=docker --location="$REGION"
gcloud builds submit "$HERE" --tag="$IMAGE"

# --- 2. GKE cluster (one e2-medium node) with Workload Identity: pods get Google identities through
# Kubernetes service accounts instead of using the node's service account
gcloud container clusters describe "$CLUSTER" --zone="$ZONE" >/dev/null 2>&1 ||
    gcloud container clusters create "$CLUSTER" --zone="$ZONE" --num-nodes=1 --machine-type=e2-medium \
        --disk-size=30 --workload-pool="$PROJECT.svc.id.goog"
gcloud container clusters get-credentials "$CLUSTER" --zone="$ZONE"

# --- 3. identity: the Kubernetes service account hw9-ksa may act as the Google service account hw4-web-server
kubectl get serviceaccount "$KSA" >/dev/null 2>&1 || kubectl create serviceaccount "$KSA"
kubectl annotate serviceaccount "$KSA" --overwrite "iam.gke.io/gcp-service-account=$WEB_SA"
gcloud iam service-accounts add-iam-policy-binding "$WEB_SA" --role=roles/iam.workloadIdentityUser \
    --member="serviceAccount:$PROJECT.svc.id.goog[default/$KSA]" >/dev/null

# --- 4. deployment, 2 pods: kubectl writes it, sed adds "serviceAccountName: hw9-ksa" to the pod template
# (the only "    spec:" line, indented 4 spaces), kubectl apply creates it
kubectl create deployment hw9-web --image="$IMAGE" --port=8080 --replicas=2 --dry-run=client -o yaml |
    sed "s/^    spec:\$/&\n      serviceAccountName: $KSA/" |
    kubectl apply -f -
kubectl rollout status deployment/hw9-web --timeout=300s

# --- 5. service: an external passthrough load balancer, port 80 -> container port 8080
kubectl get service hw9-web >/dev/null 2>&1 ||
    kubectl expose deployment hw9-web --type=LoadBalancer --port=80 --target-port=8080

# --- HW4 service 2, unchanged, on its own VM: prints the forbidden requests that the web server publishes
if gcloud compute instances describe hw9-reporter --zone="$ZONE" >/dev/null 2>&1; then
    echo "hw9-reporter already exists, skipped"
else
    gcloud compute instances create hw9-reporter --zone="$ZONE" --machine-type=e2-micro \
        --image-family=debian-12 --image-project=debian-cloud \
        --service-account="$REPORTER_SA" --scopes=cloud-platform \
        --metadata-from-file=startup-script="$HERE/../hw4/service2/startup.sh"
fi

IP=""
for _ in $(seq 60); do                 # the load balancer gets its IP 1-2 minutes after the service is created
    IP=$(kubectl get service hw9-web -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
    [ -n "$IP" ] && break
    sleep 5
done
echo
echo "Done."
echo "  web server: http://${IP:-<pending: kubectl get service hw9-web>}/pages/0.html"
echo "  pods:       kubectl get pods -o wide"
echo "  reporter:   gcloud compute ssh hw9-reporter --zone=$ZONE --command='sudo journalctl -u hw4-reporter -f'"
