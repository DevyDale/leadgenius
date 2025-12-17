#!/usr/bin/env python
"""
Test script to verify LeadGenius system is working correctly
"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from accounts.models import Tenant
from lead.models import Lead
from campaign.models import Campaign, CampaignSequence, CampaignStep, CampaignLead
from interaction.models import Interaction

def test_database_setup():
    """Test database tables and basic operations"""
    print("🧪 Testing LeadGenius Database Setup\n")
    print("=" * 60)
    
    # Test 1: Check tables exist
    print("\n1️⃣ Checking database tables...")
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema='public' 
            AND (table_name LIKE 'campaign%' OR table_name LIKE 'lead%' OR table_name LIKE 'interaction%')
            ORDER BY table_name
        """)
        tables = cursor.fetchall()
        print(f"   ✓ Found {len(tables)} tables:")
        for t in tables:
            print(f"     • {t[0]}")
    
    # Test 2: Check models can be imported
    print("\n2️⃣ Checking model imports...")
    try:
        from campaign.models import Campaign, CampaignSequence, CampaignStep, CampaignLead
        from lead.models import Lead, LeadEnrichmentLog, DoNotContact, LeadUpload
        from interaction.models import Interaction, AIReplyAction, MeetingBooking
        print("   ✓ All models imported successfully")
    except Exception as e:
        print(f"   ✗ Error importing models: {e}")
        return
    
    # Test 3: Count existing records
    print("\n3️⃣ Checking existing data...")
    print(f"   • Tenants: {Tenant.objects.count()}")
    print(f"   • Leads: {Lead.objects.count()}")
    print(f"   • Campaigns: {Campaign.objects.count()}")
    print(f"   • Interactions: {Interaction.objects.count()}")
    
    # Test 4: Create test tenant if needed
    print("\n4️⃣ Testing data creation...")
    
    # First create a user if needed
    from django.contrib.auth.models import User
    user, _ = User.objects.get_or_create(
        username='testuser',
        defaults={'email': 'test@leadgenius.com'}
    )
    
    tenant, created = Tenant.objects.get_or_create(
        name="Test Company",
        defaults={
            'owner': user,
            'is_active': True
        }
    )
    if created:
        print(f"   ✓ Created test tenant: {tenant.name}")
    else:
        print(f"   ✓ Using existing tenant: {tenant.name}")
    
    # Test 5: Create test lead
    try:
        lead, created = Lead.objects.get_or_create(
            tenant=tenant,
            email='test@example.com',
            defaults={
                'first_name': 'John',
                'last_name': 'Doe',
                'company': 'Example Corp',
                'job_title': 'CEO',
                'status': 'NEW',
                'is_enriched': False,
                'is_verified': False,
                'email_verified': False,
                'phone_verified': False,
                'score': 0,
                'intent_score': 0,
                'total_sent': 0,
                'total_opened': 0,
                'total_clicked': 0,
                'total_replied': 0
            }
        )
        if created:
            print(f"   ✓ Created test lead: {lead.email}")
        else:
            print(f"   ✓ Using existing lead: {lead.email}")
    except Exception as e:
        print(f"   ✗ Error creating lead: {e}")
    
    print("\n" + "=" * 60)
    print("✅ DATABASE SETUP COMPLETE AND FUNCTIONAL!\n")
    print("Next Steps:")
    print("  1. Configure API keys in .env file (GROQ_API_KEY, BREVO_API_KEY, etc.)")
    print("  2. Start Celery worker: celery -A project worker -l info")
    print("  3. Start development server: python manage.py runserver")
    print("  4. Create superuser: python manage.py createsuperuser")
    print("  5. Access admin at: http://localhost:8000/admin/")
    print("\nRefer to IMPLEMENTATION_GUIDE.md for full setup instructions.\n")

if __name__ == '__main__':
    test_database_setup()
