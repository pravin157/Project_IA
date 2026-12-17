---
article_id: '1060000155793'
category: Integrations
parent_category: IntoAEC Help
source_url: https://intoaecorg.freshdesk.com/en/support/solutions/articles/1060000155793-connecting-meta-lead-forms-with-intoaec
title: Connecting Meta Lead Forms with IntoAEC
---

# Connecting Meta Lead Forms with IntoAEC

## Overview

Running ads on Facebook or Instagram to find new clients? When someone fills in your Meta lead form, you want that enquiry in front of your team straight away, not sitting in Meta waiting to be downloaded.

Connecting Meta Lead Forms to IntoAEC brings your forms and the leads they collect into IntoAEC automatically, so your team can follow up while the lead is still warm. Setup takes three values from Meta:

* **Auth Token**  a secure key that lets IntoAEC read your lead forms and leads.
* **Facebook Page ID** - the ID of the Facebook Page your lead ads run from.
* **Webhook Verify Token** - a secret word that *you* choose. It lets Meta confirm it is sending new leads to the right place.

> [!TIP]
> **Tip:** Keep a blank notepad open while you work and paste each value into it as you collect it. At the end, you can paste all three into IntoAEC in one go.

## Before You Begin

* You can log in to Meta with the account linked to your business.
* You have a **Facebook Page** that your lead ads run from, and at least one Meta Lead Ads Instant Form created for it.
* An app for the integration has already been created in Meta for Developers.

## Where Your Meta Leads Go in IntoAEC

Once connected, every enquiry from your Facebook and Instagram lead ads lands in IntoAEC, ready for your team to act on:

| Where in IntoAEC | How it helps |
| --- | --- |
| **Lead Management** | Each form submission becomes a new lead, with the details the person entered in your form. No downloading CSV files from Meta or typing leads in by hand. |
| **Dashboard** | The Lead Source chart shows how many leads came from Facebook and Instagram compared with your other channels, so you can see which ads are paying off. |

* **Your sales team** sees new enquiries within moments, instead of checking Meta.
* **Your leads** hear back faster, which means more of them turn into meetings.
* **Owners and marketing** can track how ad leads move through the pipeline, from enquiry to won job.

## Part 1: Find Your Facebook Page ID

1. Go to **business.facebook.com** (Meta Business Suite) and make sure the correct business portfolio is selected.
2. Click **Settings** in the left menu.
3. Under **Accounts**, click **Pages**.
4. Select the Page your lead forms belong to and copy its **Page ID**.

---

> [!TIP]
> **Tip:** The Page ID is a long number. It is not the name of your Page or its web address.

## Part 2: Choose Your Verify Token and Set Up the Webhook

A webhook is how Meta tells IntoAEC that a new lead has come in. Think of it as a doorbell: when a lead is submitted, Meta rings, and IntoAEC answers. Here you tell Meta where the doorbell is.

1. Go to **developers.facebook.com** and click **My Apps**.
2. Select the app created for the integration to open the **App Dashboard**.
3. In the left menu, click **Webhooks**.
4. Select the **Page** product.
5. In the **Callback URL** field, enter the address provided by IntoAEC: **[ADD CALLBACK URL]**
6. In the **Verify Token** field, type a secret word or phrase of your choice, for example **my-leadforms-webhook-token-123**.
7. Click **Verify and Save**.
8. Under the webhook fields, find **leadgen** and click **Subscribe**.

---

> [!TIP]
> **Important:** Save your Verify Token somewhere safe. You will enter the exact same value in IntoAEC, and even an extra space will make verification fail. Also make sure **leadgen** is subscribed. Without it, Meta will not send new leads to IntoAEC.

## Part 3: Create Your Auth Token

The Auth Token is a permanent key that lets IntoAEC access your lead forms. You create it by adding a "system user" in Meta Business Suite and giving it access to your Page and app.

1. In Meta Business Suite, go to **Settings > Users > System users**.
2. Click **Add**, give the system user a name you will recognise (for example, "IntoAEC Lead Forms"), and choose the **Admin** role.
3. With the system user selected, click **Assign Assets**. Select your **app** and your **Facebook Page**, give **full control** permissions, and save.
4. Click **Generate Token**.
5. Select your **app** and set the token expiration to **Never**.
6. Select the permissions for lead access: **[ADD REQUIRED PERMISSIONS]**
7. Click **Generate Token**, then **copy the token immediately** and paste it into your notepad.

---

> [!TIP]
> **Important:** Meta shows the token only once. If you do not copy it, you will need to generate a new one. Treat it like a password: store it securely and never share it, because it gives access to your Page's lead data.

## Part 4: Enter Your Details in IntoAEC

You now have all three values. Time to connect them.

1. Log in to IntoAEC.
2. Go to **Integration** and find **Meta Lead Forms**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131895730/original/ODY7HFAHZMMgvT7Xa25Ood4vl-mF1-H7ig.png?1791727641)
3. Click **Connect** to open the **Configure Meta Lead Forms Settings** page.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131895752/original/ebUyvklb51oeIRgt3XhTdfNO74AGs2_Ozg.png?1791727681)

---

4. Fill in the three required fields:
   * **Auth Token** - the token you generated in Part 3.
   * **Facebook Page ID** - the Page ID you copied in Part 1.
   * **Webhook Verify Token** - the same secret word you chose in Part 2.
5. Click **Configure**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131895806/original/xuYVv7FbEksWeeJ0emjPs_q7PAu2_x-xhQ.png?1791727759)

---

> [!TIP]
> **Good to know:** The **Configure** button stays greyed out until all three fields are filled in.

## Part 5: Select Your Lead Forms

Once your details are accepted, IntoAEC lists all the lead forms from your Facebook Page. You choose which ones to bring into IntoAEC.

1. Review the list of your Meta lead forms.
2. Tick the checkbox next to each form you want to connect.
3. Click **Save**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131895876/original/agOjzpcZyiOSr1N2QNVPl81nGzOnJI8_QA.png?1791727912)

---

That's it. From now on, new leads submitted through your selected forms are sent to IntoAEC automatically.

> [!TIP]
> **Tip:** Only the forms you tick are connected. If you create a new lead form in Meta later, come back to this page to select it.

## Need Help?

If something still does not work, please contact the IntoAEC Support Team and we will be happy to help.