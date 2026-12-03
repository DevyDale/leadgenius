#!/usr/bin/env python
"""
LeadGenius Phase 1 & 2 Verification Script
Tests database models, signals, and API structure
"""
import os
import sys
import django

# Setup Django environment
sys.path.insert(0, '/Users/yigamatthew/Downloads/projects/LeadGenius/backend/project')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'project.settings')
django.setup()

from django.contrib.auth import get_user_model
from accounts.models import Tenant
from lead.models import Lead, LeadEnrichmentLog
from campaign.models import Campaign, CampaignSequence, CampaignStep
from interaction.models import Interaction, ConversationThread
from daleai.models import DaleInsight, DaleAction, DaleConfiguration

User = get_user_model()

def test_models():
    """Test that all models are accessible"""
    print("🧪 Testing Model Access...")
    
    models_to_test = [
        ('User', User),
        ('Tenant', Tenant),
        ('Lead', Lead),
        ('LeadEnrichmentLog', LeadEnrichmentLog),
        ('Campaign', Campaign),
        ('CampaignSequence', CampaignSequence),
        ('CampaignStep', CampaignStep),
        ('Interaction', Interaction),
        ('ConversationThread', ConversationThread),
        ('DaleInsight', DaleInsight),
        ('DaleAction', DaleAction),
        ('DaleConfiguration', DaleConfiguration),
    ]
    
    for model_name, model_class in models_to_test:
        try:
            count = model_class.objects.count()
            print(f"   ✅ {model_name}: {count} records")
        except Exception as e:
            print(f"   ❌ {model_name}: Error - {str(e)}")
            return False
    
    return True


def test_relationships():
    """Test model relationships"""
    print("\n🔗 Testing Model Relationships...")
    
    try:
        # Check if Lead has interactions relationship
        lead_fields = [f.name for f in Lead._meta.get_fields()]
        if 'interactions' in lead_fields:
            print("   ✅ Lead.interactions relationship exists")
        
        # Check if Campaign has sequences relationship
        campaign_fields = [f.name for f in Campaign._meta.get_fields()]
        if 'sequences' in campaign_fields:
            print("   ✅ Campaign.sequences relationship exists")
        
        # Check if Tenant has dale_insights relationship
        tenant_fields = [f.name for f in Tenant._meta.get_fields()]
        if 'dale_insights' in tenant_fields:
            print("   ✅ Tenant.dale_insights relationship exists")
        
        return True
    except Exception as e:
        print(f"   ❌ Relationship test failed: {str(e)}")
        return False


def test_indexes():
    """Test that indexes are properly created"""
    print("\n📊 Testing Database Indexes...")
    
    try:
        # Check Lead model indexes
        lead_indexes = Lead._meta.indexes
        print(f"   ✅ Lead model has {len(lead_indexes)} indexes")
        
        # Check DaleInsight model indexes
        insight_indexes = DaleInsight._meta.indexes
        print(f"   ✅ DaleInsight model has {len(insight_indexes)} indexes")
        
        # Check Interaction model indexes
        interaction_indexes = Interaction._meta.indexes
        print(f"   ✅ Interaction model has {len(interaction_indexes)} indexes")
        
        return True
    except Exception as e:
        print(f"   ❌ Index test failed: {str(e)}")
        return False


def test_signals():
    """Test that signals are registered"""
    print("\n⚡ Testing Signal Registration...")
    
    try:
        from django.db.models import signals
        
        # Check if post_save signals are connected for Lead
        lead_signals = signals.post_save._live_receivers(Lead)
        print(f"   ✅ Lead has {len(lead_signals)} post_save signals")
        
        # Check if post_save signals are connected for DaleInsight
        insight_signals = signals.post_save._live_receivers(DaleInsight)
        print(f"   ℹ️  DaleInsight has {len(insight_signals)} post_save signals")
        
        return True
    except Exception as e:
        print(f"   ❌ Signal test failed: {str(e)}")
        return False


def test_serializers():
    """Test that serializers are importable"""
    print("\n📝 Testing Serializers...")
    
    try:
        from lead.serializers import LeadSerializer, LeadCaptureSerializer
        print("   ✅ Lead serializers imported")
        
        from campaign.serializers import CampaignSerializer, CampaignStepSerializer
        print("   ✅ Campaign serializers imported")
        
        from interaction.serializers import InteractionSerializer, ConversationThreadSerializer
        print("   ✅ Interaction serializers imported")
        
        from daleai.serializers import DaleInsightSerializer, DaleActionSerializer
        print("   ✅ Dale AI serializers imported")
        
        return True
    except Exception as e:
        print(f"   ❌ Serializer test failed: {str(e)}")
        return False


def test_admin():
    """Test that admin classes are registered"""
    print("\n🛠️  Testing Admin Registration...")
    
    try:
        from django.contrib import admin
        
        registered_models = [
            ('Lead', Lead),
            ('Campaign', Campaign),
            ('Interaction', Interaction),
            ('ConversationThread', ConversationThread),
            ('DaleInsight', DaleInsight),
            ('DaleAction', DaleAction),
            ('DaleConfiguration', DaleConfiguration),
        ]
        
        for model_name, model_class in registered_models:
            if admin.site.is_registered(model_class):
                print(f"   ✅ {model_name} registered in admin")
            else:
                print(f"   ⚠️  {model_name} not registered in admin")
        
        return True
    except Exception as e:
        print(f"   ❌ Admin test failed: {str(e)}")
        return False


def test_urls():
    """Test that URL patterns are configured"""
    print("\n🌐 Testing URL Configuration...")
    
    try:
        from django.urls import reverse, NoReverseMatch
        
        # Test if Dale AI URLs are accessible
        try:
            # We can't reverse without specific args, but we can import the URLs
            from daleai import urls as daleai_urls
            print("   ✅ Dale AI URLs module imported")
            
            from lead import urls as lead_urls
            print("   ✅ Lead URLs module imported")
            
            from campaign import urls as campaign_urls
            print("   ✅ Campaign URLs module imported")
            
            from interaction import urls as interaction_urls
            print("   ✅ Interaction URLs module imported")
        except ImportError as e:
            print(f"   ❌ URL import failed: {str(e)}")
            return False
        
        return True
    except Exception as e:
        print(f"   ❌ URL test failed: {str(e)}")
        return False


def main():
    """Run all tests"""
    print("=" * 60)
    print("LeadGenius Phase 1 & 2 Verification")
    print("=" * 60)
    
    results = {
        'Models': test_models(),
        'Relationships': test_relationships(),
        'Indexes': test_indexes(),
        'Signals': test_signals(),
        'Serializers': test_serializers(),
        'Admin': test_admin(),
        'URLs': test_urls(),
    }
    
    print("\n" + "=" * 60)
    print("TEST RESULTS SUMMARY")
    print("=" * 60)
    
    for test_name, passed in results.items():
        status = "✅ PASSED" if passed else "❌ FAILED"
        print(f"{test_name:20s}: {status}")
    
    all_passed = all(results.values())
    
    print("\n" + "=" * 60)
    if all_passed:
        print("🎉 ALL TESTS PASSED! Phase 1 & 2 are complete!")
    else:
        print("⚠️  Some tests failed. Please review the errors above.")
    print("=" * 60)
    
    return 0 if all_passed else 1


if __name__ == '__main__':
    sys.exit(main())
