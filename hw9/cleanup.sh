#!/bin/bash
# Deletes everything that hw9/deploy.sh created, and the client VM of step 5:
#   bash hw9/cleanup.sh
# The Kubernetes service goes first, so that GKE removes its load balancer (forwarding rule, firewall rules)
# before the cluster is deleted. The HW4 service accounts, Pub/Sub topic and subscription, and the bucket
# are kept. A resource that does not exist is reported and skipped.
export CLOUDSDK_CORE_PROJECT=cs528-508221
ZONE=us-central1-a

if gcloud container clusters get-credentials hw9-cluster --zone=$ZONE; then
    kubectl delete service hw9-web --ignore-not-found --wait=true
fi
gcloud container clusters delete hw9-cluster --zone=$ZONE --quiet
gcloud compute instances delete hw9-reporter --zone=$ZONE --quiet
gcloud compute instances delete hw9-client --zone=$ZONE --quiet
gcloud artifacts repositories delete hw9 --location=us-central1 --quiet
gcloud iam service-accounts remove-iam-policy-binding hw4-web-server@cs528-508221.iam.gserviceaccount.com \
    --role=roles/iam.workloadIdentityUser --member="serviceAccount:cs528-508221.svc.id.goog[default/hw9-ksa]" \
    >/dev/null && echo "removed the Workload Identity binding of hw9-ksa"
