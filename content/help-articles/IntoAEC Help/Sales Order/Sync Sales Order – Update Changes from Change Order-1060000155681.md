---
article_id: '1060000155681'
category: Sales Order
parent_category: IntoAEC Help
source_url: https://intoaecorg.freshdesk.com/en/support/solutions/articles/1060000155681-sync-sales-order-update-changes-from-change-order
title: Sync Sales Order – Update Changes from Change Order
---

# Sync Sales Order – Update Changes from Change Order

The **Sync Sales Order** option helps keep a Sales Order updated when changes are made to its related Estimate through a **Change Order**.

This functionality depends on the **Change Order behavior** configured under **Change Order Preferences**.

## Change Order Preference – Change Order Behavior

Before using Sync Sales Order, the organization must have the appropriate Change Order behavior configured in:

**Settings → Preferences → Project & CRM Preferences → Change Order**

You can choose between two options:

* **Option 1: Update linked estimate** – Updates the linked Estimate with the accepted Change Order amount.
* **Option 2: Keep change order independent** – Keeps the Change Order separate and leaves the linked Estimate unchanged.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060129939974/original/yx_JrKZyXcrSpSanoFUrRyoOANwEQDGXxg.png?1790746189)

## When Does Sync Sales Order Apply?

When a Sales Order has already been created from an Estimate and changes are made through a Change Order, the **Sync Sales Order** option can be used to update the existing converted Sales Order.

The sync behavior depends on the selected Change Order preference.

### Option 1: Update Linked Estimate

When **Update linked estimate** is selected:

1. The Change Order updates the linked Estimate.
2. The converted Sales Order can then be synchronized with the updated Estimate.
3. Click **Sync Sales Order** to apply the applicable changes to the existing Sales Order.

### Option 2: Keep Change Order Independent

When **Keep change order independent** is selected:

* The Change Order remains separate from the linked Estimate.
* The linked Estimate remains unchanged.
* Therefore, the Change Order does not update the Estimate or its converted Sales Order through the Estimate.

## How to Sync a Sales Order

1. Go to the required **Project**.
2. Open the **Estimate** module.
3. Open the Estimate that was converted into a Sales Order.
4. Create or apply the required **Change Order**.
5. When applicable, the **Sync Sales Order** option will be available.
6. Click **Sync Sales Order**.
7. The applicable changes are synchronized with the existing Sales Order.

> **Pro tip:** Configure the Change Order behavior before creating Change Orders so your Estimate and converted Sales Order follow the intended workflow.