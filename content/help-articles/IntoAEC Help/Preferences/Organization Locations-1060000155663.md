---
article_id: '1060000155663'
category: Preferences
parent_category: IntoAEC Help
source_url: https://intoaecorg.freshdesk.com/en/support/solutions/articles/1060000155663-organization-locations
title: Organization Locations
---

# Organization Locations

# Organization Locations - Setting Up Clock-In Locations

## Overview

Organization Locations are the site or office locations your team is allowed to clock in and out from. Once set up here, they're used in the Time Sheet - when someone clocks in, the system checks their current position against these locations to confirm they're actually on-site.

## Getting There

Click **Settings** (the gear icon) in the top right, select **Preferences**, then go to **Organization Locations**.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060128319286/original/OIhzXIzJeqpjqbSpSuAH9gk7XsQeLPXkxA.png?1789993136)

## Adding a Location

1. Click **Add Location** in the top right.
2. Search for the address, or move the map marker to pinpoint the exact spot.
3. Set the **Tracking radius** (in meters) - this defines how close someone needs to be to this pin to count as "at" this location.
4. Click **Save**.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060128319753/original/eN2kdps6Ylto9aOYk_1myv-v2acr8PvF9w.png?1789993208)

Once saved, the location appears in the table with its address, coordinates, radius, and who pinned it.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060128320546/original/Vx6xUoH15MnGeucAVXm-Iuc0y_jxXM_sCw.png?1789993343)

## Deleting a Location

Click the delete option on a location row. You'll be asked to confirm before it's removed.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060128320690/original/s8ZKk8LXFsopnTSvNhCmhhrq63OFewOmWA.png?1789993375)

---

> [!WARNING]
> **Important:** Deleting a location is permanent. Make sure it's no longer needed for clock-in before removing it.

## How This Shows Up at Clock-In

When someone clocks in from the Time Sheet, they're asked to select an organization location - but only locations that contain their current position are shown as available. If their device's location isn't detected, they'll see a message asking them to check their location settings and retry, with a shortcut to **Add or edit organization locations** right from that screen.  
![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060128321501/original/pqYqC_S4McjGJTI5CHKPPmm0v2HU8z8a9w.png?1789993539)

---

> [!TIP]
> **Note:** If a user's current location doesn't fall within any configured location's radius, they won't be able to select that location to clock in from. Make sure the tracking radius is wide enough to comfortably cover the site.