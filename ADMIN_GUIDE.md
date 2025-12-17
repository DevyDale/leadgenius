# Quick Admin Guide - LeadGenius AI SDR

## Creating Your First Campaign

### Step 1: Create a Superuser
```bash
cd /Users/yigamatthew/Downloads/projects/LeadGenius/backend/project
python manage.py createsuperuser
# Enter username, email, and password when prompted
```

### Step 2: Access Admin Interface
1. Navigate to: http://localhost:8000/admin/
2. Login with superuser credentials
3. You'll see sections for: Accounts, Campaign, Interaction, Lead

---

## Sample Data Creation Guide

### 1. Create a Tenant (if not exists)
Navigate to: **Accounts > Tenants > Add Tenant**

Required fields:
- **Name:** Your Company Name (e.g., "Acme Corp")
- **Owner:** Select your superuser
- **Is active:** ✓ Check this box
- Optional: Add Brevo API keys if you have them

---

### 2. Create Leads

#### Option A: Via Admin Interface
Navigate to: **Lead > Leads > Add Lead**

**Required Fields:**
- **Tenant:** Select your tenant
- **First name:** John
- **Last name:** Doe
- **Email:** john.doe@example.com
- **Status:** NEW
- **Is enriched:** ☐ Uncheck (will enrich later)
- **Is verified:** ☐ Uncheck
- **Email verified:** ☐ Uncheck
- **Phone verified:** ☐ Uncheck
- **Score:** 0
- **Intent score:** 0
- **Total sent:** 0
- **Total opened:** 0
- **Total clicked:** 0
- **Total replied:** 0

**Optional But Recommended:**
- Company: "Example Corp"
- Job title: "CEO"
- Source: "Manual Entry"

#### Option B: Via API (Bulk Upload)
```bash
curl -X POST http://localhost:8000/api/leads/bulk-upload/ \
  -H "Content-Type: multipart/form-data" \
  -F "file=@leads.csv"
```

**CSV Format:**
```csv
first_name,last_name,email,company,job_title
John,Doe,john@example.com,Example Corp,CEO
Jane,Smith,jane@techcorp.com,Tech Corp,CTO
Bob,Johnson,bob@startup.io,Startup Inc,Founder
```

---

### 3. Create a Campaign

Navigate to: **Campaign > Campaigns > Add Campaign**

**Required Fields:**
- **Tenant:** Select your tenant
- **Name:** "Q1 2024 Outreach"
- **Description:** "Cold outreach to tech executives"
- **Primary channel:** EMAIL
- **Status:** DRAFT (don't set to ACTIVE yet)
- **Daily limit:** 100
- **Time zone:** (leave blank or enter "America/New_York")
- **Enable ab test:** ☐ Uncheck for now
- **Total leads:** 0
- **Total sent:** 0
- **Total delivered:** 0
- **Total opened:** 0
- **Total clicked:** 0
- **Total replied:** 0
- **Total bounced:** 0
- **Total unsubscribed:** 0
- **Total meetings booked:** 0

**Optional:**
- Send window start: 09:00 AM
- Send window end: 05:00 PM

Save the campaign. You'll get a campaign ID.

---

### 4. Create Campaign Sequence

Navigate to: **Campaign > Campaign sequences > Add Campaign sequence**

**Required Fields:**
- **Campaign:** Select your campaign
- **Name:** "Main Outreach Sequence"
- **Is default:** ✓ Check
- **Variant:** A

Save it. Note the sequence ID.

---

### 5. Create Campaign Steps

#### Step 1: Initial Email
Navigate to: **Campaign > Campaign steps > Add Campaign step**

**Required Fields:**
- **Sequence:** Select your sequence
- **Step type:** MESSAGE
- **Order:** 0
- **Channel:** EMAIL
- **Subject:** "Quick question about {{company}}"
- **Message template:**
```
Hi {{first_name}},

I noticed {{company}} is in the {{industry}} space. We're helping similar companies increase lead generation by 300%.

Would love to show you how we did this for [similar company].

Are you available for a quick 15-minute call this week?

Best,
Your Name
```
- **Total sent:** 0
- **Total delivered:** 0
- **Total opened:** 0
- **Total clicked:** 0
- **Total replied:** 0

#### Step 2: Wait Period
Navigate to: **Campaign > Campaign steps > Add Campaign step**

**Required Fields:**
- **Sequence:** Same sequence
- **Step type:** DELAY
- **Order:** 1
- **Delay days:** 2
- **Delay hours:** 0
- **Total sent:** 0
- **Total delivered:** 0
- **Total opened:** 0
- **Total clicked:** 0
- **Total replied:** 0

#### Step 3: Follow-up Email
Navigate to: **Campaign > Campaign steps > Add Campaign step**

**Required Fields:**
- **Sequence:** Same sequence
- **Step type:** MESSAGE
- **Order:** 2
- **Channel:** EMAIL
- **Subject:** "Re: Quick question about {{company}}"
- **Message template:**
```
Hi {{first_name}},

Just following up on my previous email. I know you're busy!

I wanted to share a quick case study of how we helped [similar company] achieve [specific result].

Would you be interested in seeing how we could do the same for {{company}}?

Best,
Your Name
```
- **Total sent:** 0
- **Total delivered:** 0
- **Total opened:** 0
- **Total clicked:** 0
- **Total replied:** 0

---

### 6. Assign Leads to Campaign

Navigate to: **Campaign > Campaign leads > Add Campaign lead**

**For Each Lead You Want to Add:**
**Required Fields:**
- **Campaign:** Select your campaign
- **Lead:** Select a lead
- **Sequence:** Select your sequence
- **Current step order:** 0
- **Status:** QUEUED
- **Total sent:** 0
- **Total opened:** 0
- **Total clicked:** 0
- **Has replied:** ☐ Uncheck

**Or Use API:**
```bash
curl -X POST http://localhost:8000/api/campaigns/{campaign_id}/assign-leads/ \
  -H "Content-Type: application/json" \
  -d '{
    "lead_ids": [1, 2, 3, 4, 5]
  }'
```

---

### 7. Start Campaign

Once everything is set up:

1. Go back to your Campaign
2. Change **Status** from DRAFT to **ACTIVE**
3. Save

**Important:** Make sure Celery worker is running!
```bash
celery -A project worker -l info
```

The campaign will now:
1. Send the first message to all queued leads
2. Track opens, clicks, replies
3. Automatically progress leads through the sequence
4. Handle AI reply parsing
5. Book meetings when requested

---

## Monitoring Campaign Progress

### Via Admin Interface
1. Navigate to: **Campaign > Campaigns**
2. Click on your campaign
3. Scroll down to see:
   - Total sent
   - Total delivered
   - Total opened
   - Total clicked
   - Total replied
   - Total meetings booked

### Via API
```bash
curl http://localhost:8000/api/campaigns/{campaign_id}/analytics/
```

---

## Testing AI Reply Handling

### Simulate Inbound Reply
```bash
curl -X POST http://localhost:8000/api/interactions/inbound/ \
  -H "Content-Type: application/json" \
  -d '{
    "lead_id": 1,
    "campaign_id": 1,
    "channel": "EMAIL",
    "message_text": "Yes, I would love to schedule a meeting next Tuesday at 2pm.",
    "thread_id": "thread_123"
  }'
```

This will:
1. Create an Interaction record
2. Trigger AI analysis (sentiment, intent, summary)
3. Generate suggested reply
4. Check if meeting was requested
5. Potentially book the meeting automatically

---

## Useful Admin Filters

### View Only Active Campaigns
Navigate to **Campaign > Campaigns**, then use right sidebar filters:
- Status: ACTIVE

### View Leads That Replied
Navigate to **Campaign > Campaign leads**, then filter:
- Has replied: Yes

### View Today's Interactions
Navigate to **Interaction > Interactions**, then filter by date

---

## Common Admin Tasks

### Pause a Campaign
1. Navigate to the campaign
2. Change status to PAUSED
3. Save

### Resume a Campaign
1. Change status back to ACTIVE
2. Save

### View Lead Enrichment History
1. Navigate to **Lead > Lead enrichment logs**
2. Filter by lead to see all enrichment attempts

### Add Leads to DNC List
1. Navigate to **Lead > Do not contacts**
2. Add email
3. Select reason (UNSUBSCRIBED, BOUNCED, MANUAL)

---

## API Testing with cURL

### Create a Lead
```bash
curl -X POST http://localhost:8000/api/leads/ \
  -H "Content-Type: application/json" \
  -d '{
    "tenant": 1,
    "first_name": "Test",
    "last_name": "User",
    "email": "test@example.com",
    "company": "Test Corp",
    "job_title": "Manager",
    "status": "NEW",
    "is_enriched": false,
    "is_verified": false,
    "email_verified": false,
    "phone_verified": false,
    "score": 0,
    "intent_score": 0,
    "total_sent": 0,
    "total_opened": 0,
    "total_clicked": 0,
    "total_replied": 0
  }'
```

### Enrich a Lead
```bash
curl -X POST http://localhost:8000/api/leads/{lead_id}/enrich/
```

### Get Lead Score
```bash
curl http://localhost:8000/api/leads/{lead_id}/score/
```

### Start Campaign
```bash
curl -X POST http://localhost:8000/api/campaigns/{campaign_id}/start/
```

---

## Troubleshooting

### Campaign Not Sending Messages
1. **Check Celery worker is running**
   ```bash
   celery -A project worker -l info
   ```

2. **Check campaign status is ACTIVE**
   - Go to admin, verify status

3. **Check leads are in QUEUED or ACTIVE status**
   - Navigate to Campaign leads

4. **Check API keys are configured**
   - Brevo API key in .env

### Leads Not Being Enriched
1. **Check enrichment API keys**
   - HUNTER_API_KEY in .env
   - CLEARBIT_API_KEY in .env

2. **Manually trigger enrichment**
   ```bash
   curl -X POST http://localhost:8000/api/leads/{lead_id}/enrich/
   ```

### AI Not Working
1. **Check GROQ_API_KEY is set**
   ```bash
   echo $GROQ_API_KEY
   ```

2. **Check Celery worker logs**
   - Look for AI task execution

---

## Next Steps

1. ✅ Created superuser
2. ✅ Logged into admin
3. ✅ Created tenant
4. ✅ Created leads
5. ✅ Created campaign with sequences
6. ✅ Added campaign steps
7. ✅ Assigned leads to campaign
8. ✅ Started campaign
9. ⏳ Monitor campaign performance
10. ⏳ Handle inbound replies with AI
11. ⏳ Book meetings automatically

**You're ready to start sending campaigns!** 🚀
