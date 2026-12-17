---
article_id: '1060000155983'
category: Lead
parent_category: IntoAEC Help
source_url: https://intoaecorg.freshdesk.com/en/support/solutions/articles/1060000155983-how-to-add-upload-and-sync-leads-and-projects-in-intoaec
title: How to Add, Upload, and Sync Leads and Projects in IntoAEC
---

# How to Add, Upload, and Sync Leads and Projects in IntoAEC

IntoAEC provides multiple ways to create and manage leads and projects. You can add records manually, upload data using Excel files, or synchronize information directly from Google Sheets. You can also create meeting records using Google Sheets, making it easier to manage leads, projects, and scheduled meetings in one place.

This guide explains how to add leads and projects, upload Excel files, configure Google Sheets synchronization, and create meetings through sheet synchronization.

## **1. How to Add a Lead**

Follow these steps to create a new lead in IntoAEC.

1. Log in to your IntoAEC account.
2. Navigate to **CRM** from the left-side menu.
3. Open the **All Leads** page.
4. Click **Create Lead** in the top-right corner.
5. Select one of the available options:

   * **Add New:** Create a lead manually.
   * **Upload:** Import leads from an Excel file.
   * **Sync Sheets:** Synchronize lead information from Google Sheets.

Choose the appropriate option based on how you want to add your lead data.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361150/original/gFmj-t1-RcsyFz_vuayus0e0oQGiOlBQjw.png?1792491121)*

## **2. How to Add a Project**

Follow these steps to create a new project in IntoAEC.

1. Log in to your IntoAEC account.
2. Navigate to **Projects** from the left-side menu.
3. Open the **All Projects** page.
4. Click **Add Client** in the top-right corner.
5. Select one of the available options:

   * **Add New:** Add a client and project manually.
   * **Upload:** Import client and project information from an Excel file.
   * **Sync Sheets:** Synchronize client and project information from Google Sheets.

Choose the appropriate option to add your project information.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361187/original/4m2uI6J5Kz_k_3bt_OAVEKfkBWQ_t28Csg.png?1792491152)*

## **3. How to Upload Leads and Projects Using Excel**

IntoAEC allows you to import lead and project information from an Excel file. During the upload process, you can map the columns in your spreadsheet to the corresponding fields in IntoAEC.

### Step 1: Select Upload

1. Navigate to **CRM → All Leads** to upload leads, or **Projects → All Projects** to upload project information.
2. Click **Create Lead** or **Add Client**, respectively.
3. Select **Upload**.
4. Choose the Excel file you want to import.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361201/original/tDKlfBE_WOe9Db_5jdF6Mh2PQdLqoTquqw.png?1792491177)*

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361245/original/yXI9MO1FPqVbh9sC7Rm-be1yvDqSLKNcKA.png?1792491205)*

### **Step 2: Map the Excel Columns**

After uploading the Excel file, the **Map Sheet Columns** window appears.

1. Review the fields displayed in the mapping window.
2. Select the corresponding Excel column for each IntoAEC field.
3. Leave fields empty if you do not want to import data into them.
4. Ensure that the required fields are mapped correctly.
5. Click **Continue** to proceed.

The fields available for mapping include:

* Lead Name
* Project Name
* Project Type
* Email and Mobile
* Address, City, State, Country, and ZIP Code
* Source and Location
* Project Area and Project Budget
* Created On
* Assignees and Reporter
* Lead Tags and Lead Stage
* Notes

The exact fields available depend on the selected import workflow and the data supported by your uploaded spreadsheet.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361279/original/DztbCJOKlFZ3O5IlA2FC31bqtd93ELtcxA.png?1792491236)*

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361304/original/nzBxHuEsXvot0v3ykRUjnd1FpJMQ1Yr_Gw.png?1792491264)*

### **Step 3: Complete the Import**

Review the column mappings and continue with the import process. Make sure the required information is provided before completing the upload.

**Note:** You can also import notes through the Excel upload process by mapping the Notes column to the corresponding field, where supported.

## **4. How to Synchronize Leads and Projects Using Google Sheets**

You can connect a Google Spreadsheet to IntoAEC to synchronize lead or client information without manually uploading an Excel file.

### **Step 1: Configure Your Google Account**

Before synchronizing Google Sheets, make sure your Google account is configured and connected to IntoAEC.

1. Navigate to the lead or project creation page.
2. Click **Sync Sheets**.
3. If your Google account is not configured, IntoAEC will display a message indicating that Google integration needs to be configured.
4. Click **Configure** and complete the required account setup.
5. Return to the Google Sheets synchronization process.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361332/original/ej9Tewju5u164zhTHcz0D5yz1unu96GZ5Q.png?1792491295)*

### **Step 2: Review the Google Sheets Sync Information**

When you open the synchronization window, IntoAEC displays instructions explaining how the Google Sheets integration works.

Before proceeding, ensure that:

* Your Google Spreadsheet is accessible to IntoAEC.
* The spreadsheet is shared using the **Anyone with the link — Viewer** permission, as instructed in the application.
* The first row contains column headers.
* The spreadsheet contains the information you want to synchronize.
* Required fields are available in the spreadsheet.

Enter the Google Sheet URL in the provided field and click **Configure** to continue.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361376/original/hhwW0tphTD9TiKZjxUKS9n7lFBIe-h1MSA.png?1792491347)*

### **Step 3: Select the Synchronization Destination**

After configuring the Google Sheet, the **Column Mapping** panel appears.

Depending on the selected workflow, you can configure the spreadsheet to create leads or meetings. When using the project workflow, you can synchronize the supported client and project information.

Select the relevant destination and map the Google Sheet columns to the corresponding IntoAEC fields.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361473/original/Nkv3QhwX3m0iGzQDuLfhlkWJ5q73KAwGQg.png?1792491413)*

### **Step 4: Map the Google Sheet Columns**

Match the columns in your spreadsheet with the appropriate IntoAEC fields.

For leads and projects, the available fields may include:

* Lead or Client Name
* Project Name
* Email and Mobile
* Address, City, State, Country, and ZIP Code
* Project Budget and Project Location
* Project Area and Project Description
* Lead Stage
* Other supported lead and project fields

Select the correct spreadsheet column for each field. Review all required mappings before saving.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361498/original/Kom7RCvr4P6F-RIH7ydU2bQdIWLfL_V4VQ.png?1792491446)*

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361517/original/DRI6qL2t2lP2Kj8kaaDTBwubtVchCslLHQ.png?1792491475)*

### **Step 5: Save the Configuration**

Once the required fields have been mapped, click **Save** to complete the configuration.

IntoAEC will synchronize the Google Sheet according to the configured settings. Follow the instructions displayed in the application and avoid repeatedly adding the same sheet, as this may create duplicate records in workflows where duplicate matching does not apply.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361737/original/ebAanJAjus-40Bbs6X5sfrXTqghzmcCsqQ.png?1792491651)*

## **5. How to Create Meetings Using Google Sheets**

In addition to creating leads and synchronizing project information, IntoAEC supports creating meetings from Google Sheets through the meeting synchronization workflow.

### Step 1: Enable Meeting Synchronization

Open the Google Sheets column mapping panel and select the **Meeting** option. Enable the relevant Lead and Meeting tabs as required by your spreadsheet configuration.

Choose **Create Meeting** as the synchronization destination.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361784/original/qcGwoGZgTgd0cmc844_f4l5ARHNRccp0PA.png?1792491690)*

### **Step 2: Map the Meeting Fields**

Map the Google Sheet columns to the available meeting fields.

The required meeting information includes:

* Meeting Title
* Start Date
* Start Time
* Lead Name
* Lead Email or Lead Mobile

Additional supported fields include:

* End Date
* End Time
* Meeting Type
* Location
* Description
* Participants

Ensure that the mandatory fields are mapped correctly. The lead's email or mobile number is used to identify the associated contact. If the contact does not already exist, the system can create the lead first, provided the required lead information is available.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361816/original/caWIGoLWfshyAgbf9Rqsf1wdnktBmgrjNw.png?1792491739)*

### **Step 3: Review the Meeting Configuration**

Before saving, verify that the meeting and lead fields are mapped correctly.

Meeting dates support the formats shown in the application, including DD/MM/YYYY and MM/DD/YYYY. Time values can use 12-hour or 24-hour formats. If the meeting type is not mapped, the application defaults it to Offline.

Click **Save** to complete the configuration.

*![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1060133361846/original/sJA-pGkubHB2huiHUZdDIZgXsMyMimBMBA.png?1792491787)*

## **6. Important Notes About Google Sheets Synchronization**

* **Google account configuration:** Configure your Google account before attempting to synchronize a spreadsheet.
* **Spreadsheet permissions:** Share the spreadsheet using the access permissions specified in the application.
* **Column headers:** Ensure that the first row contains column headers.
* **Required lead fields:** Lead Name is required when creating leads. Email and Mobile are recommended for matching existing contacts.
* **Required meeting fields:** Meeting Title, Start Date, Start Time, Lead Name, and Lead Email or Lead Mobile are required for meeting creation.
* **Date and time formats:** Use supported date and time formats to avoid synchronization errors.
* **Duplicate handling:** Repeated synchronization using the same email or mobile number can reuse an existing lead rather than create a duplicate, according to the application's matching rules.
* **Column mapping:** Verify the mappings before saving to ensure that the correct information is imported into the intended fields.

## **Conclusion**

IntoAEC makes it easier to manage leads and projects by supporting manual entry, Excel imports, and Google Sheets synchronization. You can also create meetings from spreadsheet data, helping streamline lead management and meeting scheduling.

By choosing the appropriate method and mapping the required fields correctly, you can bring your data into IntoAEC more efficiently and keep your business information organized.