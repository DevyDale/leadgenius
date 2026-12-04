"""The sales qualification field catalogue (Phase 3). Lives in tools/ so
record_qualification can build its schema without importing the agents
package (which needs every tool registered first). Profiles, scoring and
questions: agents/qualification.py."""

CATALOGUE = {
    'requirements': {'label': 'What they need', 'type': 'string', 'max_length': 500},
    'budget': {'label': 'Budget', 'type': 'string', 'max_length': 100},
    'timeline': {'label': 'When', 'type': 'string', 'max_length': 100},
    'quantity': {'label': 'How many', 'type': 'string', 'max_length': 60},
    'occasion': {'label': 'Occasion', 'type': 'string', 'max_length': 100},
    'delivery_method': {'label': 'Dine-in, collection or delivery', 'type': 'string', 'max_length': 60},
    'preferences': {'label': 'Preferences', 'type': 'string', 'max_length': 300},
    'property_type': {'label': 'Property type', 'type': 'string', 'max_length': 100},
    'location': {'label': 'Area or location', 'type': 'string', 'max_length': 100},
    'bedrooms': {'label': 'Bedrooms', 'type': 'string', 'max_length': 30},
    'financing': {'label': 'How they will pay', 'type': 'string', 'max_length': 100},
    'service_type': {'label': 'Service needed', 'type': 'string', 'max_length': 150},
    'current_situation': {'label': 'Their situation now', 'type': 'string', 'max_length': 300},
    'decision_maker': {'label': 'Decision maker', 'type': 'string', 'enum': ['YES', 'NO', 'UNKNOWN']},
    # The agent's impression, kept for the team but never scored as a fact.
    'purchase_intent': {'label': 'AI impression of readiness', 'type': 'string', 'enum': ['LOW', 'MEDIUM', 'HIGH']},
}
