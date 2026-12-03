# Harbor — shipment tracking platform

## Overview

Harbor is the shipment tracking platform Northwind uses to follow parcels
from warehouse to doorstep. It is the largest system Taylor has worked on:
roughly forty services, two million tracking events a day.

## Architecture

Services are written in Python with FastAPI, backed by PostgreSQL. Tracking
events flow through Kafka. Kafka was chosen over a plain job queue because
the team needed to replay a day of events after an incident, and a log can be
replayed where a queue cannot.

## What Taylor owned

Taylor personally owned the event ingestion service, the component that
receives carrier webhooks and publishes normalized events. They also owned
the go-live cutover described in their experience.

## Hardest problem

Carriers resend the same webhook when they time out, so the same event
arrived several times. Taylor fixed it with idempotency keys derived from the
carrier's event id, stored in PostgreSQL with a unique constraint, so a
duplicate is rejected before it is published.
