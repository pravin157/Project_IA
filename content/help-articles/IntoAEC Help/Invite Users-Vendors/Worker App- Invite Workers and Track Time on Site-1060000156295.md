---
article_id: '1060000156295'
category: Invite Users/Vendors
parent_category: IntoAEC Help
source_url: https://intoaecorg.freshdesk.com/en/support/solutions/articles/1060000156295-worker-app-invite-workers-and-track-time-on-site
title: 'Worker App: Invite Workers and Track Time on Site'
---

# Worker App: Invite Workers and Track Time on Site

## Overview

The IntoAEC worker app lets your site crew clock in and out from their own phone, with no email or password. You choose how clock-in is verified (site location alone, or a site QR code plus location, with optional face recognition), and every hour lands in the timesheet, ready for approval.

| Step | Where | Who |
| --- | --- | --- |
| 1. Invite workers | Web: Invite Worker | Admin or supervisor |
| 2. Pin your organization locations | Web: Preferences > Organization Locations | Admin |
| 3. Choose clock-in settings | Web: Preferences > Clock-In Settings | Admin |
| 4. Pin project sites and print QR codes | Web: Project > Project Location | Admin or project manager |
| 5. Log in and register face | Mobile app | Worker |
| 6. Clock in, take breaks, clock out | Mobile app | Worker |

## Step 1: Invite Your Workers

1. Open the user menu at the top right and select **Invite Worker**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141344184/original/UftLZ8DBV4wNSDt4B0RnrLAIVtKqB5aXRA.png?1796646765)
2. Choose how to add workers:
   * **Start from Scratch:** add workers one by one with a guided flow.
   * **Upload Template:** upload many workers at once from an Excel or CSV file. Download the template from the same window.
3. Click **Proceed**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141344314/original/OT8Ybo2LUTmh0WR6OXCs8nhKg5xqgy5J7g.png?1796646785)

---

4. In **Add Individual Worker**, fill in:
   * **Worker Name** (required)
   * **Mobile number** with country code (required). The worker logs in with this number.
   * **Worker Type** (required), for example Mason or Electrician
   * **Rate**, **Working Hours** and **Overtime Rate** (optional)
   * **IP address** (optional)
5. To invite more people at once, click **Add Another Worker**.
6. Click **Add**.

---

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141344497/original/SGtgKMGHN1tOCVpbcTnChiRPEJIlAAHEcg.png?1796646821)

A success message confirms the worker is invited and shows the mobile number they'll log in with, with the next steps and the Google Play and App Store links to share.  
![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141344651/original/xAWrs4QWOqH3ezJ_OLx1ycbmw3K_3uOQ7w.png?1796646868)

---

> [!NOTE]
> **Good to know:** Each mobile number can belong to only one worker. An invite fails if the number already exists, or if it appears twice in the same list.

## Step 2: Pin Your Organization Locations

Organization locations are your main sites or offices, each with a geofence radius that sets where workers can clock in.

1. Go to **Preferences** and open **Organization Locations**.
2. Click **Add Location**.
3. Search for the address or move the map marker to the exact spot.
4. Enter the **Tracking radius** in metres. It must be more than 0.
5. Click **Save**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141344782/original/xX35BxU1cBGWA6SJ0dmHbGH8aRm6rBIe_g.png?1796646894)

---

Saved locations are listed with their address, coordinates, radius and who pinned them. You can edit a location or its radius, or delete it.

## Step 3: Choose Your Clock-In Settings

Clock-In Settings decide how workers clock in on the mobile app across your organization. Go to **Preferences > Clock-In Settings**.  
![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141344912/original/ETpr2B_koFYCQ77X5rA0cEWnqqoDyTP8MQ.png?1796646935)

### Clock-in method

| Method | How workers clock in |
| --- | --- |
| **Project location** | The worker's GPS must be inside the site's radius. |
| **QR code scan and project location** | The worker scans the site QR code, and their GPS must also be inside that site's radius. |

### Face recognition

Turn on **Require face recognition to clock in and resume work** so only the invited worker can clock in. When it's on, a worker can't clock in until their face is registered.

### Location monitoring (auto breaks)

Turn on **Auto breaks when a worker leaves the site** to pause the timer when a clocked-in worker leaves the site radius, and resume it when they return. Choose how often location is checked: every 5, 10, 15 or 30 minutes. This setting is available only when the clock-in method uses project location.

Click **Save** to apply.

> [!NOTE]
> **Good to know:** A project can override these organization settings with its own. Use **Reset to organization settings** on the project to go back to the defaults.

## Step 4: Pin Project Sites and Print QR Codes

Each project can have its own site pins. These are what the mobile app checks for GPS and QR clock-in.

1. Open the project and click **Project Location**.
2. Click **Create Pin Location**.
3. Search for the site address or move the marker, then enter the **Tracking Radius** in metres.
4. Click **Pin Location**.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141345136/original/ZgIt1X2ssCNb9cINJIfyzWBhl4ktz7PpSA.png?1796646971)

---

---

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141345230/original/6bSArM9lXp3domWXtpphp6n2SedyPzIMrQ.png?1796647003)

A QR code is created for the site. Download and print the QR card and put it up at the site entrance, so workers can scan it when they arrive. You can edit or delete a pin at any time.

> [!NOTE]
> **Tip:** Keep mobile tracking turned on for the pin. If tracking or the QR code is off for a pin, the clock-in options on mobile are limited for that site.

## Step 5: Worker Login and Face Registration (Mobile)

1. The worker installs the IntoAEC app from Google Play or the App Store and taps **Login as Worker**.
2. They enter the mobile number you registered for them, with the right country code, and tap **Send code**.
3. They enter the 6-digit code sent by SMS and tap **Log in**. If the code doesn't arrive, they can resend it or change the number.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141345292/original/_sOUYH11DlNb_S80ou-4OOlKR8alz6y0mQ.png?1796647025)

---

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141345486/original/-PHvdos_8x6ixxftIg13x9igdNH-lG52Mw.png?1796647063)

---

---

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141345692/original/yUSjtzKSyvGcIDsh2VU8pXOj-lhNGr_gCA.png?1796647126)

On first login, if face recognition is on, the home screen asks the worker to register their face:

4. Tap **Register Face ID**.
5. Read the consent screen, tick **I have read this and agree**, and tap **Continue to face scan**.
6. Hold the phone at face level and keep the face inside the frame until the scan completes.  
   ![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141345889/original/BwaGifRyPaRKAbrofLPfrSg5v1lWA68oeA.png?1796647166)

---

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141346140/original/hdr3vOILN89Nk9RsQOZgSTyrABKB6oZrWw.png?1796647232)

---

> [!NOTE]
> **Supervisors can help:** If a worker can't register on their own, a supervisor opens **Time Tracking > Site workers** on mobile, finds the worker marked **Face not registered**, and taps **Register face**.

The consent screen explains that the worker's face and location are used only to record their hours. Location is never checked when they're clocked out, and face data can be deleted on request or when they leave the company.

## Step 6: Clock In, Take Breaks and Clock Out (Mobile)

1. On site, the worker taps **Clock In**. Depending on your settings, the app checks their location, asks them to scan the site QR code, and verifies their face.
2. Once clocked in, the timer runs. The worker can tap **Take Break** or **Clock Out** at any time.
3. If auto breaks are on and the worker leaves the site, the timer pauses, and resumes when they return.
4. To finish, the worker taps **Clock Out**, reviews the hours worked and break time, adds an optional description, and taps **Confirm**.![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141346401/original/meWP2trEdfE_ri9jSdeqYl4BUl_yJ8c2lw.png?1796647289)

---

---

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141346511/original/zLnRSvtNzo8X8TRaOcz-bf79EOJDDeCaZQ.png?1796647312)

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141346564/original/4od4h1_bVLJzEBxF3CXyEk9cxK3qrzZtMA.png?1796647332)

The shift appears in the worker's timesheet with the clock-in and clock-out times, marked **Pending Approval** until a supervisor approves it.

![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060141346809/original/4ck3nUct2pJ3zYjgVQFG9WkKewym4ejglA.png?1796647402)

## For Supervisors on Mobile

* Mark shift attendance for workers as **Present**, **Half** or **Absent**.
* Register faces for workers who haven't enrolled yet.
* Create and edit shifts linked to a site pin location.

## If Something Doesn't Work

| Problem | What to check |
| --- | --- |
| Worker can't log in | The number matches the one invited, including the country code. |
| Clock In is blocked | If face recognition is on, the worker's face must be registered first. |
| "Outside the site" when on site | Location is turned on for the app, and the site pin and radius are correct. Increase the radius if the site is large. |
| QR scan doesn't work | The worker is scanning the QR code for their own project site, and the pin has QR turned on. |

## Need Help?

If something still doesn't work, contact the IntoAEC Support Team and we'll be happy to help.