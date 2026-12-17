---
article_id: '1060000154545'
category: Integrations
parent_category: IntoAEC Help
source_url: https://intoaecorg.freshdesk.com/en/support/solutions/articles/1060000154545-connecting-xero-with-intoaec
title: Connecting Xero with IntoAEC
---

# Connecting Xero with IntoAEC

## Overview

Connect your Xero account to IntoAEC to sync your accounting records and keep your financial data aligned across both platforms. Once connected, your contacts, invoices, credit notes, payments, and refunds are brought into IntoAEC and stay up to date automatically.

The integration works in two stages:

1. **Initial Sync (one-time)** - imports your existing historical data from Xero.
2. **Automatic Sync** - keeps all future updates synced without any manual work.

## Connecting Your Xero Account

1. Go to **Settings > Integrations > Accounting** and find **Xero Integration**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060130776315/original/n3rpOwAHSgZWonuLyY5De0wMavrHO7VV2g.png?1791191634)
2. Click **Configure**.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060130776631/original/Ga_xqayvJrbEwOt0qmQv-U2F1OB1ScJfgw.png?1791191686) 

---

3. You are redirected to the Xero login page. Sign in with your Xero credentials.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060130776921/original/CwEIHh5DqFOIIBnrXnK7XEeEaNNtuk8k-A.png?1791191731)
4. If you have more than one organization, select the one you want to connect to IntoAEC.
5. Review the permissions being requested.
6. Click **Allow Access** to authorize the integration.  
     
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060130784146/original/UCHgEtTHoDS_lrFWhNrz9d3_5rncUqjWqA.png?1791192712)

---

Once authorization is complete, you are redirected back to IntoAEC and the Xero integration status shows **Connected**.  
![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060130785108/original/XE1tTS3OYPQesXRljq4GP6GidTQWPNWeMA.png?1791192857)

---

> [!TIP]
> **Why it matters:** Connecting Xero means your invoices, payments, and other accounting records no longer need to be entered twice - what happens in Xero is reflected in IntoAEC, so your project financials stay accurate and up to date.

## Completing the Initial Sync (One-Time)

Before automatic syncing becomes active, a one-time historical sync must be completed. This imports your existing accounting data from Xero into IntoAEC, including contacts, invoices, credit notes, payments, and refunds.

1. After the connection is established, click **Sync**.
2. The **Sync Contacts** popup appears. For each contact, select a **Project** (mandatory).
3. Enter a **Reference Number** (optional, but recommended).
4. Click **Sync** to start the import.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060130788260/original/Uge1oyoCrkydvbxwAt-m65cZhPs8339kQQ.png?1791193292)  
     
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060130787969/original/CYVD3KfOApC4QfJqRDZj00KQQbfaxSXXgg.png?1791193269)

---

> [!TIP]
> **Important:** The initial sync is a one-time process. The Sync Contacts popup will not appear again after it is completed, so double-check your project selections before clicking **Sync**. Automatic sync only activates once the initial sync is complete.

## How Automatic Sync Works

Once the initial sync is done, you do not need to click **Sync** or import anything again. Whenever something changes in Xero, IntoAEC is updated automatically, so both systems always show the same information.

These changes in Xero are picked up automatically:

* You **create or update an invoice**
* You **record a payment**
* You **create a credit note**
* You **process a refund**
* You **update a contact**

Just keep working in Xero as usual. There is nothing extra to set up or maintain.

## Where You'll See Your Xero Data in IntoAEC

Once synced, your Xero records show up in the places your team already works, linked to the right client and project:

| Where in IntoAEC | What you'll see |
| --- | --- |
| **Money Matters** | Xero invoices, payments, credit notes and refunds, in each client's ledger. See at a glance what has been billed, what's paid and what's still outstanding. |
| **Project Financial tab** | Invoices and payments mapped to a project appear in that project's financials, so the project manager sees billed and received amounts without asking accounts. |
| **Dashboards and Reports** | Revenue and financial dashboards include your Xero figures, giving owners an up-to-date view of cash flow across all projects. |

---

> [!NOTE]
> **Keep Xero as your accounting source:** Sync runs one way, from Xero to IntoAEC. Make accounting changes, such as editing an invoice or recording a payment, in Xero, and IntoAEC updates automatically. Changes made in IntoAEC are not sent back to Xero.

## Matching Xero Records to Projects

To make sure records sync to the correct project, enter your IntoAEC Project ID in the **Reference Number** field in Xero. This mapping helps IntoAEC associate each Xero record with the right project.

> [!TIP]
> **Tip:** Make it a habit to add the IntoAEC Project ID as the Reference Number whenever you create an invoice, credit note, or other record in Xero. It keeps your project financials accurate without extra clean-up later.

## Need Help?

If the integration is not completed successfully or you notice syncing issues, please contact the IntoAEC Support Team and we will be happy to help.