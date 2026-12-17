---
article_id: '1060000154715'
category: Integrations
parent_category: IntoAEC Help
source_url: https://intoaecorg.freshdesk.com/en/support/solutions/articles/1060000154715-connecting-quickbooks-with-intoaec
title: Connecting QuickBooks with IntoAEC
---

# Connecting QuickBooks with IntoAEC

## Overview

Your project work lives in IntoAEC, and your books live in QuickBooks. Connecting the two means your finance team and your project team are always looking at the same numbers, with no double entry and no chasing down which invoice was paid.

Once connected, your contacts, invoices, credit notes, payments, and refunds flow into IntoAEC and stay up to date on their own. Setup happens in two stages:

1. **Initial Sync (one-time)** - brings your existing history from QuickBooks into IntoAEC and assigns each contact to a project.
2. **Automatic Sync** - keeps everything current from then on, with nothing for you to do.

## What Gets Synced

* **Contacts** - the clients and companies you do business with
* **Invoices** - what you have billed on your projects
* **Credit Notes** - adjustments and credits issued
* **Payments** - money received against your invoices
* **Refunds** - money returned to clients

## Connecting Your QuickBooks Account

1. Go to **Settings > Integrations > Accounting** and find **QuickBooks Integration**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131178818/original/tjdcw0HBZfBHrIVZ0fMnRT9m6hvbdGv2xw.png?1791352219)![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131180624/original/oaBL27ftabS4xH5EEahZzRYHYWVdyilnmA.png?1791352475)
2. Click **Configure**.

---

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131180398/original/MuB9TL-h6ZSsynZmX06IOVwXLibfpaxgPg.png?1791352435)

3. You are taken to the QuickBooks sign-in page. Sign in with your QuickBooks credentials.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131180825/original/iNbQyyKi5GdDT2HMyD1nkGG44lgrm_2lTg.png?1791352514)
4. If you have access to more than one company, select the one you want to connect to IntoAEC.
5. Review the permissions being requested.
6. Click **Allow Access** (or the equivalent confirmation button) to authorize the integration.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131181844/original/MI07Yq5CFJGywomyUg5l5Uv7AkKPCvGXRQ.png?1791352682)

---

That's it for the connection. You are sent back to IntoAEC, where the QuickBooks integration status now shows **Connected**.  
![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131182288/original/bCVylq5hpKPOud5Not2clZXz5G7t8AiSVQ.png?1791352731)

---

> [!TIP]
> **Why it matters:** Without a connection, every invoice and payment has to be entered in two places, and the two never quite match. With QuickBooks connected, your project financials in IntoAEC reflect what your accountant sees in QuickBooks, so reviews and billing conversations start from the same page.

## Completing the Initial Sync (One-Time)

Before automatic syncing begins, IntoAEC needs to bring in your existing QuickBooks history and learn which project each contact belongs to. You only do this once.

1. After the connection is established, click **Sync**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131182518/original/vedrl0MnpLV9946xwWkSoN8E8RZR3JLWjg.png?1791352769)
2. The **Sync Contacts** popup opens. For each contact, choose the **Project** they belong to (required).
3. Add a **Reference Number** (optional, but recommended).
4. Click **Sync** to start the import.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131186755/original/aSXpA0WCpzCtrVH_z4RR4sfEe2y6RMHGmQ.png?1791353357)

---

IntoAEC then imports your historical contacts, invoices, credit notes, payments, and refunds from QuickBooks.

> [!TIP]
> **Important:** The initial sync happens only once, and the Sync Contacts popup will not appear again after it is completed. Take a moment to double-check your project selections before clicking **Sync**. Automatic sync starts only after the initial sync is complete.

## How Automatic Sync Works

After the initial sync, you do not need to click **Sync** or import anything again. Whenever something changes in QuickBooks, IntoAEC is updated automatically, so both systems always show the same information.

These changes in QuickBooks are picked up automatically:

* You **create or update an invoice**
* You **record a payment**
* You **create a credit note**
* You **process a refund**
* You **update a contact**

Just keep working in QuickBooks as usual. There is nothing extra to set up or maintain.

## Where You'll See Your QuickBooks Data in IntoAEC

Once synced, your QuickBooks records show up in the places your team already works, linked to the right client and project:

| Where in IntoAEC | What you'll see |
| --- | --- |
| **Money Matters** | QuickBooks invoices, payments, credit notes and refunds, in each client's ledger. See at a glance what has been billed, what's paid and what's still outstanding. |
| **Project Financial tab** | Invoices and payments matched to a project appear in that project's financials, so the project manager sees billed and received amounts without asking accounts. |
| **Dashboards and Reports** | Revenue and financial dashboards include your QuickBooks figures, giving owners an up-to-date view of cash flow across all projects. |

---

> [!NOTE]
> **Keep QuickBooks as your accounting source:** Sync runs from QuickBooks to IntoAEC. Make accounting changes, such as editing an invoice or recording a payment, in QuickBooks, and IntoAEC updates automatically.

## Matching QuickBooks Records to Projects

To make sure each record lands on the right project, enter your IntoAEC Project ID in the **Reference Number** field in QuickBooks. IntoAEC uses it to match every invoice, credit note, and payment to the correct project.

> [!TIP]
> **Tip:** Make adding the IntoAEC Project ID a habit whenever you create an invoice or credit note in QuickBooks. A few seconds now saves you from sorting out unmatched records later.

## Need Help?

If the connection does not complete or you notice records that are not syncing, please contact the IntoAEC Support Team and we will be happy to help.