---
article_id: '1060000098743'
category: Integrations
parent_category: IntoAEC Help
source_url: https://intoaecorg.freshdesk.com/en/support/solutions/articles/1060000098743-connecting-meta-whatsapp-with-intoaec
title: Connecting Meta WhatsApp with IntoAEC
---

# Connecting Meta WhatsApp with IntoAEC

## Overview

Your clients already use WhatsApp. Connecting it to IntoAEC means you can receive their messages and reply to them right inside your workspace, instead of juggling phones, personal chats, and screenshots.

Setup involves a few steps in Meta (the company behind WhatsApp and Facebook) and then one quick step in IntoAEC. You will collect **four values** along the way and paste them into IntoAEC at the end:

* **Webhook Verify Token** - a secret word that *you* choose. It lets Meta confirm it is talking to the right IntoAEC connection.
* **Auth Token** - a secure key that lets IntoAEC send messages on your behalf.
* **Meta Phone Number ID** - the ID of your WhatsApp Business number (not the phone number itself).
* **WhatsApp Business Account ID** - the ID of the WhatsApp Business Account that owns that number.

> [!TIP]
> **Tip:** Keep a blank notepad open while you work and paste each value into it as you collect it. By the end, you will have everything ready to paste into IntoAEC in one go.

## Before You Begin

* You can log in to Meta with the account linked to your business (the Gmail account used for your business).
* Your business already has a **WhatsApp Business Account** with a phone number connected.
* An app for the WhatsApp integration has already been created in Meta for Developers.

## Where You'll Use WhatsApp in IntoAEC

Once connected, WhatsApp becomes one more way your team reaches leads and clients, straight from IntoAEC:

| Where in IntoAEC | How it helps |
| --- | --- |
| **Chats** | Lead and client messages arrive in IntoAEC, and your team replies from there. No more forwarding screenshots or asking who said what. |
| **Sending documents** | Send a Questionnaire, Estimate, Proposal and other documents to a lead or client on WhatsApp, where they're most likely to open it. |
| **Automation** | Send WhatsApp messages automatically from your workflows. Add **Send WhatsApp** as an **Action** card to send a message straight away, or set it inside a **Delay** card to send it after a set time. For example, send a welcome message as soon as a new lead comes in, and a follow-up two days later. |
|  |  |

* **Your clients** keep using the app they already have. Nothing new to install.
* **Your team** stops using personal phones and personal numbers for client work.
* **Owners and managers** can see client conversations in one place, even when a team member is away or leaves.

## Part 1: Log In to Meta

1. Log in to Meta (Facebook) using the Gmail account linked to your business.
2. When prompted, select or enter your **Business Facebook account**, not a personal profile.

> [!TIP]
> **Important:** Do all of the following steps under your business account. Settings created under a personal profile will not work for this integration.

## Part 2: Connect the Message Doorbell (Webhook)

A webhook is how Meta tells IntoAEC that a customer has sent you a message. Think of it as a doorbell: when someone rings, IntoAEC answers. Here you tell Meta where the doorbell is.

1. Go to **developers.facebook.com**.
2. From the top navigation, click **My Apps**.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131706866/original/oo548dENdBVwlrni7BruAfwur7uY1kAYHg.png?1791538208)

---

3. Select the app that was created for the WhatsApp integration. This opens the **App Dashboard**.
4. In the left menu, click **Webhooks**.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131707254/original/zrbbItYpVU_OL8m_4jlsebwaT_t6vFgCgA.png?1791538305)

---

5. In the **Callback URL** field, enter this address exactly as shown:  
   **https://proposal.intoaec.ai/chat-external?eventType=HANDLE\_WHATSAPP\_WEBHOOK**
6. In the **Verify Token** field, type a secret word or phrase of your choice, for example **my-whatsapp-webhook-token-123**.
7. Click **Verify and Save**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131708720/original/ZoVyrUmz_I_QditosbbBSTiD3f-F6VZhJg.png?1791538638)

---

Meta checks the address and your token straight away. If both are correct, the webhook is saved.

> [!TIP]
> **Important:** Save your Verify Token somewhere safe. You will need to enter the exact same value in IntoAEC later. Even an extra space will make verification fail.

## Part 3: Create Your Auth Token

The Auth Token is a permanent key that lets IntoAEC send WhatsApp messages for your business. You create it by adding a "system user" in Meta Business Suite and giving it access to your app and WhatsApp account.

1. Go to **business.facebook.com** (Meta Business Suite) and make sure the correct business portfolio is selected.
2. Click **Settings** in the left menu.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131709309/original/LPIc1GB2fJ701byCxm0WI87j2WilXaQU5A.png?1791538742)

---

3. Under **Users**, click **System users**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131709606/original/OWKm7FKiB1d1Z8-ziluXEPYBkUQaZ-F9Eg.png?1791538792)

---

4. Click **Add** to create a system user. Give it a name you will recognise (for example, "IntoAEC WhatsApp") and choose the **Admin** role, so the token has full access to your assets.
5. With the new system user selected, click **Assign Assets**.
6. Select your **app** and your **WhatsApp Business Account**.
7. Give **full control** permissions for each one, then save.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131713838/original/8w3YCFLySi3CM_GnxM9ebQVFgpRvRBA-AA.png?1791539629)

---

8. Click **Generate Token**.
9. In the window that opens:
   * Select your **app**.
   * Set the token expiration to **Never**, so the connection does not stop working later.
   * Select these three permissions: **whatsapp\_business\_messaging**, **whatsapp\_business\_management**, and **business\_management**.
10. Scroll down and click **Generate Token**.
11. **Copy the token immediately** and paste it into your notepad.

> [!TIP]
> **Important:** Meta shows the token only once. If you do not copy it, you will need to generate a new one. Treat it like a password: store it securely and never share it outside this setup, because it gives access to your WhatsApp Business Account.

## Part 4: Copy Your Phone Number ID and WhatsApp Business Account ID

1. Go back to **developers.facebook.com** and open your app.
2. In the left menu, click **WhatsApp**, then **API Setup**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131710498/original/9judiWmJrCPw_ALekEhg-zaNwau-kIgMFA.png?1791538927)

---

3. Under the **From** phone number dropdown, copy the **Phone Number ID**.
4. On the same screen, copy the **WhatsApp Business Account ID**.  
     
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131711355/original/nh-F0i-SHJFPiwqYVcAaeHEUQ16Ole1IDQ.png?1791539127)

---

> [!TIP]
> **Tip:** The Phone Number ID is a long number that identifies your WhatsApp number. It is **not** the phone number your customers see, so do not enter your actual phone number in IntoAEC.

## Part 5: Turn On Incoming Messages

1. Still in Meta for Developers, click **WhatsApp > Configuration** in the left menu.
2. In the Webhook section, check that the **Callback URL** and **Verify Token** match the ones you entered in Part 2.
3. Under **Webhook fields**, find **messages** and click **Subscribe**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131711671/original/t0XPcH5GbypLmC3E4dooHnNpxRw037SIUg.png?1791539212)

---

> [!TIP]
> **Important:** The **messages** field must be subscribed. If it is not, Meta will not pass your customers' messages to IntoAEC, and incoming messages will not appear in the application.

## Part 6: Create Your Message Templates

WhatsApp only lets a business start a conversation using a pre-approved message, called a **template**. (Replying within an ongoing customer conversation is different.) You create templates in WhatsApp Manager, and Meta reviews them before you can use them.

1. Go to **business.facebook.com** (Meta Business Suite).
2. In the left menu, click **All tools**.
3. Click **WhatsApp Manager**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131711841/original/BtOKJQcwBHc6nvx-GeFPdW6fA-yr3ID1sg.png?1791539260)  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131712219/original/Hkg4qUqa4Qt-Dypd_Qj1rAIHdOZauwd5Pg.png?1791539339)

---

4. Open **Message Templates** and click **Create Template**.
5. Choose a **category** (for example, Utility or Marketing), enter a **template name**, and select the **language**.
6. Write your message: header, body (with variables if needed), footer, and buttons as required.
7. Submit the template for **Meta review and approval**.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131712572/original/chW8tNXFaufTKleRE0rsD_S9_qxjq9yGXw.png?1791539413)

---

> [!TIP]
> **Good to know:** Meta usually approves templates within a few minutes, but it can take up to 24 hours. Only templates with an **Approved** status can be used to send messages from IntoAEC. Templates that are Pending or Rejected cannot be used. Repeat this step whenever you need a new type of outbound message.

Want a head start? On the Meta WhatsApp configuration page in IntoAEC, there is a link to download WhatsApp message templates that you can upload to your Meta account.

## Part 7: Enter Your Details in IntoAEC

You now have all four values. Time to connect them.

1. Log in to IntoAEC.
2. Go to **Integration** and find **Meta for WhatsApp**.
3. Click **Connect** to open the configuration page.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131712858/original/rPc0Brc19zZFkFsmjTE_Gp5CnPF41jr2iA.png?1791539468)

---

4. Fill in the fields:
   * **Auth Token** — the token you generated in Part 3.
   * **Meta Phone Number ID** — copied in Part 4.
   * **WhatsApp Business Account ID** — copied in Part 4.
   * **Webhook Verify Token** — the same secret word you chose in Part 2.
5. Click **Configure** to save.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060131713219/original/PSDr6ddJS4MZ0WkCONy6cIaBjtkIFfLF7A.png?1791539519)

---

> [!TIP]
> **Tip:** After saving, sync your WhatsApp templates in IntoAEC before you start sending messages, so your approved templates are available to choose from.

## Part 8: Test Your Connection

A quick two-way test confirms everything is working.

1. **Test incoming:** From a different phone, send a WhatsApp message to your connected business number. Check that it appears in IntoAEC.
2. **Test outgoing:** From IntoAEC, send a message using an approved template. Check that it arrives on WhatsApp.

## If Something Does Not Work

* **Meta will not verify the webhook:** check that the Callback URL is entered exactly as shown, and that the Verify Token is identical in Meta and IntoAEC, with no extra spaces.
* **Incoming messages do not appear in IntoAEC:** check that the **messages** field is subscribed (Part 5).
* **Outgoing messages are not delivered:** check that your Auth Token was copied in full, and that the template you are using has an **Approved** status.
* **Lost your Auth Token:** generate a new one in Part 3 and update it in IntoAEC.

## Need Help?

If something still does not work, please contact the IntoAEC Support Team and we will be happy to help.