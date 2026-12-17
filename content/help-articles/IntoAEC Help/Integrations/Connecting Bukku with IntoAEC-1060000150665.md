---
article_id: '1060000150665'
category: Integrations
parent_category: IntoAEC Help
source_url: https://intoaecorg.freshdesk.com/en/support/solutions/articles/1060000150665-connecting-bukku-with-intoaec
title: Connecting Bukku with IntoAEC
---

# Connecting Bukku with IntoAEC

## Overview

Bring your numbers and your projects under one roof. Connecting Bukku to IntoAEC links your accounting with the project work it belongs to, so your finance team and your project team stop working in separate worlds.

Setup takes just two things from your Bukku account: an **Authorization Key** and your **Subdomain**. Once connected, your invoices, credit notes, receipts, and refunds from each project's **Money Matters** module can be synced to Bukku, with no re-typing and no copy-paste.

## Connecting Your Bukku Account

1. Go to **Settings > Integration** and find **Bukku**.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131158639/original/zcfQLHx0uQMGWrDv0Ad3tKTXQLebbrSNzg.png?1791349276)

1. Click **Connect**.

---

3. The **Configure Bukku** window opens. Enter your **Authorization Key**.
4. Enter your **Subdomain**.
5. Click **Configure**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131161568/original/9AnHJfln94aA4VUfS6KpbhrRdDQMZXNbCw.png?1791349725)

---

Not sure where to find these two details? The next section shows you exactly where they are in Bukku.

## Finding Your Authorization Key and Subdomain in Bukku

**Authorization Key (API Key)**

1. Log in to your Bukku account.
2. Go to **Settings** (top-right or sidebar).  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131161920/original/u8gAetbvGonp8Su4QLXFlXpz3xC37Zu0YQ.png?1791349797)
3. Open **API / Developer Settings / Integrations**.  
     
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131164728/original/uJnUtuky7ajRT7tQYAIV-aeg7BaN75F0BA.png?1791350270)
4. Generate a new Authorization Key, or copy your existing one.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131164180/original/z1dkRFhHRirABfMST4M9mBOkL4AhwWMpsA.png?1791350187)

---

**Subdomain**

Your subdomain is the first part of your Bukku web address. For example, if your Bukku URL is **https://yourcompany.bukku.my**, your subdomain is **yourcompany** (the part before **.bukku.my**).

> [!TIP]
> **Tip:** When you copy the Authorization Key, make sure no extra spaces are copied with it. A stray space is the most common reason a connection fails. Also, you may need admin permissions in Bukku to access the API settings.

## Confirming the Currency

After you click **Configure**, a confirmation popup appears:

*"The currency set in localization will be used. Make sure the localization currency matches the one in Bukku. Are you sure you want to continue?"*

Check that the currency in your IntoAEC localization settings is the same as the currency in your Bukku account, then click **Yes** to continue.  
  
![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131165031/original/jkPHMn8JGgo9OrunIURjUVjVKdHpdtvFoQ.png?1791350323)

---

> [!TIP]
> **Why it matters:** IntoAEC sends invoices to Bukku using your localization currency. If it does not match your Bukku currency, the amounts in your books could be wrong, so it is worth a quick check before you confirm.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131165704/original/eziheHQOKYz_tmQItUY_FZxffyPcixqtxw.png?1791350392)

## Checking the Connection

Go back to the **Integration** page. The Bukku status now shows **Connected**.  
![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131165992/original/t59Wb6Uf6ippFzCHWjlvewFrGPwEcbGLhg.png?1791350447)

---

## Syncing Records to Bukku

You sync records to Bukku from within each project, in the **Money Matters** module. The same steps work for all four record types: **Invoice**, **Credit Note**, **Receipt**, and **Refund**.

1. Open the project and go to **Money Matters**.  
     
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131177145/original/F_AelMIkX1_3l2D0y8KDHJe8YrwQbDqSTw.png?1791351936)
2. Select the tab you need: **Invoice**, **Credit Note**, **Receipt**, or **Refund**.
3. Click **Sync Bukku**.
4. In the Bukku popup, enter the **Serial No.** and confirm to sync right away.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131176841/original/TG-YGlbAntWFP8YSkywm7eboaOEkHQp5Sw.png?1791351891)

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131174519/original/MWKWGdEk66aTLWKUw_fnJJ0bYIFHVucJpA.png?1791351604)

---

> [!TIP]
> **Good to know:** Entering the Serial No. syncs the record immediately. If you skip it, the record is still sent to Bukku automatically, but it will appear after a short while, based on the scheduled sync time.

## How It Helps Your Team

With Bukku connected, your team bills from the project in IntoAEC, and your books in Bukku fill themselves in:

| You do this in IntoAEC | Bukku gets this |
| --- | --- |
| Raise an **Invoice** in a project's Money Matters, for example from a sales order, an approved change order or a progress claim | A matching sales invoice in your Bukku books, with the same amount and currency |
| Issue a **Credit Note** for an adjustment or credit | The credit note, so the client's balance in Bukku stays correct |
| Record a **Receipt** when the client pays | The payment received, so your accountant can see which invoices are paid |
| Process a **Refund** | The refund, so money returned to the client is in your books too |

* **Project teams** keep working in IntoAEC, where every invoice and payment stays linked to its project and client.
* **Your accountant** works in Bukku as usual, with every record already there. No re-typing, and no chasing the project team for invoice details.
* **Owners** see project billing in IntoAEC and the full books in Bukku, and both show the same figures.

> [!NOTE]
> **Raise billing records in IntoAEC:** Sync runs from IntoAEC to Bukku. Create invoices, credit notes, receipts and refunds for your projects in IntoAEC and sync them, rather than entering them again in Bukku, to avoid duplicate records.

## Need Help?

If the connection does not complete or a record does not sync, please contact the IntoAEC Support Team and we will be happy to help.