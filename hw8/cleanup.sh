#!/bin/bash
# Deletes everything that hw8/deploy.sh creates, in dependency order (load balancer first, VMs last):
#   bash hw8/cleanup.sh
# The HW4 service accounts, Pub/Sub topic and subscription, and the bucket are kept.
# A resource that does not exist is reported and skipped.
export CLOUDSDK_CORE_PROJECT=cs528-508221
REGION=us-central1

gcloud compute forwarding-rules delete hw8-lb-rule --region=$REGION --quiet
gcloud compute addresses delete hw8-lb-ip --region=$REGION --quiet
gcloud compute backend-services delete hw8-backend --region=$REGION --quiet
gcloud compute health-checks delete hw8-hc --region=$REGION --quiet
gcloud compute instance-groups unmanaged delete hw8-ig-a --zone=us-central1-a --quiet
gcloud compute instance-groups unmanaged delete hw8-ig-b --zone=us-central1-b --quiet
gcloud compute instances delete hw8-web-a hw8-reporter --zone=us-central1-a --quiet
gcloud compute instances delete hw8-web-b --zone=us-central1-b --quiet
gcloud compute firewall-rules delete hw8-allow-http --quiet
