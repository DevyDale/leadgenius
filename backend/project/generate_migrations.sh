#!/bin/bash
# generate_migrations.sh - Generate all necessary migrations

echo "🚀 Generating migrations for LeadGenius..."

# Lead app migrations
echo "📝 Creating lead migrations..."
python manage.py makemigrations lead

# Campaign app migrations
echo "📝 Creating campaign migrations..."
python manage.py makemigrations campaign

# Interaction app migrations
echo "📝 Creating interaction migrations..."
python manage.py makemigrations interaction

# Accounts app migrations
echo "📝 Creating accounts migrations..."
python manage.py makemigrations accounts

echo "✅ All migrations created!"
echo ""
echo "Next steps:"
echo "1. Review the generated migrations in each app's migrations/ folder"
echo "2. Run: python manage.py migrate"
echo "3. Check for any errors and resolve dependencies"
echo ""
echo "💡 Tip: If you see dependency issues, you may need to:"
echo "   - Add dependencies in migration files"
echo "   - Run migrations in order: accounts → lead → campaign → interaction"
