# Lumen — analytics dashboard

## Overview

Lumen is an internal analytics dashboard for the operations team, showing
delivery times and carrier performance. Taylor designed and built its
charting components.

## Stack

The frontend uses TypeScript and React, with D3 for the charts. Data comes
from a small read-only API over the reporting database.

## Performance

The first version froze the browser once a chart held more than a hundred
thousand points. Taylor moved rendering from SVG to canvas and added
server-side downsampling, which brought redraws under fifty milliseconds.
