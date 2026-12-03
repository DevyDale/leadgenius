# 🚀 LeadGenius Phase 3 - Frontend & Dashboard Integration

## Phase 1 & 2 Status: ✅ COMPLETE

Your backend is now **production-ready** with:
- ✅ 20+ optimized database models
- ✅ 25+ RESTful API endpoints
- ✅ Dale AI fully integrated
- ✅ Signal-driven automation
- ✅ Multi-tenant architecture
- ✅ Comprehensive admin panels

---

## 📋 Phase 3 Overview

Build the cyberpunk neon dashboard with Vue 3, real-time Dale AI assistance, and drag-and-drop campaign builder.

### Key Deliverables:
1. **Dashboard Home** (`/dashboard`)
2. **Lead Management** (`/leads`)
3. **Campaign Builder** (`/campaigns`)
4. **Conversation Panel** (`/messages`)
5. **Dale AI Chat Interface**
6. **Settings & Configuration** (`/settings`)

---

## 🎨 Design Requirements

### Aesthetic:
- **Theme**: Cyberpunk neon with dark backgrounds
- **Colors**: Electric blue (#00f7ff), neon pink (#ff006e), toxic green (#39ff14)
- **Fonts**: Orbitron for headings, Inter for body
- **Effects**: Glassmorphism cards, glowing borders, pulsing badges
- **Animation**: Lottie-animated AI brain for Dale

### Components:
- Glassmorphic cards with backdrop blur
- Neon glow on hover
- Gradient borders
- Animated "LIVE" badges
- Real-time activity feed
- Drag-and-drop interfaces

---

## 🛠️ Tech Stack for Phase 3

### Frontend Framework:
```json
{
  "core": "Vue 3 (Composition API)",
  "styling": "TailwindCSS",
  "icons": "Heroicons",
  "charts": "ApexCharts",
  "animations": "Lottie + GSAP",
  "drag-drop": "Sortable.js",
  "websockets": "Socket.io-client",
  "http": "Axios",
  "state": "Pinia",
  "router": "Vue Router"
}
```

---

## 📁 Recommended Frontend Structure

```
frontend/
├── public/
│   ├── index.html
│   └── lottie/
│       └── ai-brain.json
├── src/
│   ├── main.js
│   ├── App.vue
│   ├── router/
│   │   └── index.js
│   ├── stores/
│   │   ├── auth.js
│   │   ├── leads.js
│   │   ├── campaigns.js
│   │   ├── dale.js
│   │   └── websocket.js
│   ├── views/
│   │   ├── Dashboard.vue
│   │   ├── Leads.vue
│   │   ├── Campaigns.vue
│   │   ├── Messages.vue
│   │   └── Settings.vue
│   ├── components/
│   │   ├── common/
│   │   │   ├── GlassCard.vue
│   │   │   ├── NeonButton.vue
│   │   │   └── LiveBadge.vue
│   │   ├── dale/
│   │   │   ├── DaleChat.vue
│   │   │   ├── DaleInsightCard.vue
│   │   │   └── DaleBrain.vue
│   │   ├── leads/
│   │   │   ├── LeadTable.vue
│   │   │   ├── LeadCard.vue
│   │   │   └── LeadFilters.vue
│   │   ├── campaigns/
│   │   │   ├── CampaignBuilder.vue
│   │   │   ├── SequenceEditor.vue
│   │   │   └── StepCard.vue
│   │   └── dashboard/
│   │       ├── StatsCard.vue
│   │       ├── ActivityFeed.vue
│   │       └── PerformanceChart.vue
│   ├── composables/
│   │   ├── useDale.js
│   │   ├── useWebSocket.js
│   │   └── useApi.js
│   ├── utils/
│   │   ├── api.js
│   │   ├── websocket.js
│   │   └── formatting.js
│   └── assets/
│       ├── styles/
│       │   ├── main.css
│       │   └── cyberpunk.css
│       └── fonts/
│           └── Orbitron/
├── package.json
├── vite.config.js
├── tailwind.config.js
└── .env
```

---

## 🔌 API Integration Examples

### 1. Connect to Dale AI

> **Deprecated — Dale "ask" (Milestone 6):** `POST /api/dale/conversations/ask/` no longer answers questions. It returns `deprecated: true` with `Deprecation: true` and `Sunset: Wed, 30 Jun 2027 00:00:00 GMT` headers and will be removed after that date. Use the **Business Assistant** instead: `POST /api/receptionist/businesses/{id}/agents/assistant/ask/` with `{"message": "..."}` (see `backend/project/docs/AGENTS.md`). It answers only from the business's real records. The other `/api/dale/` endpoints (insights, actions, learning, metrics, config) still work; changing `/api/dale/config/` needs the account owner or an admin.

```javascript
// composables/useDale.js
import { ref, computed } from 'vue'
import axios from 'axios'

export function useDale() {
  const insights = ref([])
  const loading = ref(false)
  const unreadCount = computed(() => 
    insights.value.filter(i => !i.is_read).length
  )

  const fetchInsights = async () => {
    loading.value = true
    try {
      const response = await axios.get('/api/dale/insights/')
      insights.value = response.data
    } finally {
      loading.value = false
    }
  }

  // The Dale "ask" endpoint is deprecated (no longer answers). Questions go to
  // the Business Assistant, which answers from the business's real records.
  const askDale = async (businessId, message) => {
    const response = await axios.post(
      `/api/receptionist/businesses/${businessId}/agents/assistant/ask/`,
      { message }
    )
    return response.data
  }

  const markAsRead = async (insightId) => {
    await axios.post(`/api/dale/insights/${insightId}/mark_read/`)
    await fetchInsights()
  }

  return {
    insights,
    loading,
    unreadCount,
    fetchInsights,
    askDale,
    markAsRead
  }
}
```

### 2. Real-time WebSocket Connection

```javascript
// composables/useWebSocket.js
import { ref, onMounted, onUnmounted } from 'vue'
import io from 'socket.io-client'

export function useWebSocket() {
  const socket = ref(null)
  const connected = ref(false)
  const liveActivity = ref([])

  onMounted(() => {
    socket.value = io('ws://localhost:8000')
    
    socket.value.on('connect', () => {
      connected.value = true
    })

    socket.value.on('new_insight', (data) => {
      // New Dale AI insight
      liveActivity.value.unshift({
        type: 'insight',
        ...data,
        timestamp: new Date()
      })
    })

    socket.value.on('new_reply', (data) => {
      // Lead replied
      liveActivity.value.unshift({
        type: 'reply',
        ...data,
        timestamp: new Date()
      })
    })

    socket.value.on('meeting_booked', (data) => {
      // Meeting booked
      liveActivity.value.unshift({
        type: 'meeting',
        ...data,
        timestamp: new Date()
      })
    })
  })

  onUnmounted(() => {
    if (socket.value) {
      socket.value.disconnect()
    }
  })

  return {
    connected,
    liveActivity
  }
}
```

### 3. Lead Management

```javascript
// stores/leads.js
import { defineStore } from 'pinia'
import axios from 'axios'

export const useLeadsStore = defineStore('leads', {
  state: () => ({
    leads: [],
    filters: {
      status: null,
      score_min: 0,
      score_max: 100
    },
    pagination: {
      page: 1,
      per_page: 50,
      total: 0
    }
  }),

  getters: {
    highPriorityLeads: (state) => 
      state.leads.filter(lead => lead.score >= 80),
    
    readyLeads: (state) => 
      state.leads.filter(lead => lead.status === 'READY')
  },

  actions: {
    async fetchLeads() {
      const params = {
        ...this.filters,
        page: this.pagination.page,
        per_page: this.pagination.per_page
      }
      
      const response = await axios.get('/api/leads/', { params })
      this.leads = response.data.results
      this.pagination.total = response.data.count
    },

    async enrichLead(leadId) {
      await axios.post(`/api/leads/${leadId}/enrich/`)
      await this.fetchLeads()
    }
  }
})
```

---

## 🎯 Key Pages to Build

### 1. Dashboard (`/dashboard`)

**Features**:
- 4 stat cards: Leads, Replies, Meetings, Active Campaigns
- Live activity feed (real-time via WebSocket)
- Dale AI insights panel with animated brain
- Performance charts (ApexCharts)
- Quick actions sidebar

**API Calls**:
```javascript
GET /api/leads/?status=NEW            // New leads count
GET /api/interactions/?direction=INBOUND&has_replied=true  // Replies
GET /api/interactions/?meeting_booked=true  // Meetings
GET /api/campaigns/?status=ACTIVE     // Active campaigns
GET /api/dale/insights/?is_read=false // Unread insights
```

---

### 2. Leads (`/leads`)

**Features**:
- Sortable, filterable table
- Status badges (color-coded)
- Score indicators (0-100 with color gradient)
- Bulk actions (enrich, add to campaign, update status)
- CSV upload modal
- Lead detail modal

**API Calls**:
```javascript
GET /api/leads/                       // List all leads
POST /api/leads/                      // Create lead
PUT /api/leads/{id}/                  // Update lead
POST /api/leads/{id}/enrich/          // Enrich lead
POST /api/leads/bulk_action/          // Bulk operations
```

---

### 3. Campaigns (`/campaigns`)

**Features**:
- Campaign cards with status indicators
- Drag-and-drop sequence builder (Sortable.js)
- Step editor with variable picker
- AI "Magic" button for message generation
- Real-time analytics (open rate, reply rate)
- Active/Paused toggle

**API Calls**:
```javascript
GET /api/campaigns/                   // List campaigns
POST /api/campaigns/                  // Create campaign
GET /api/campaigns/{id}/              // Get campaign details
POST /api/campaigns/{id}/add_leads/   // Add leads to campaign
PUT /api/campaigns/{id}/steps/{step_id}/  // Update step
```

---

### 4. Messages (`/messages`)

**Features**:
- Conversation threads list
- Message timeline
- AI sentiment badges
- Suggested replies (from Dale AI)
- Meeting booking interface
- Auto-reply toggle

**API Calls**:
```javascript
GET /api/interactions/                // List interactions
GET /api/interactions/?thread_id={id} // Get thread messages
POST /api/interactions/               // Send message
GET /api/interactions/{id}/suggested_reply/  // Get AI suggestion
POST /api/interactions/{id}/book_meeting/    // Book meeting
```

---

## 🎨 Cyberpunk CSS Examples

### Glassmorphism Card:
```css
.glass-card {
  background: rgba(15, 15, 35, 0.7);
  backdrop-filter: blur(10px);
  border: 1px solid rgba(0, 247, 255, 0.2);
  border-radius: 16px;
  box-shadow: 0 8px 32px 0 rgba(0, 247, 255, 0.15);
}

.glass-card:hover {
  border-color: rgba(0, 247, 255, 0.5);
  box-shadow: 0 8px 32px 0 rgba(0, 247, 255, 0.3);
  transform: translateY(-2px);
  transition: all 0.3s ease;
}
```

### Neon Button:
```css
.neon-button {
  background: linear-gradient(135deg, #00f7ff, #ff006e);
  border: none;
  border-radius: 8px;
  color: white;
  padding: 12px 24px;
  font-family: 'Orbitron', sans-serif;
  text-transform: uppercase;
  letter-spacing: 1px;
  box-shadow: 0 0 20px rgba(0, 247, 255, 0.5);
  cursor: pointer;
  transition: all 0.3s ease;
}

.neon-button:hover {
  box-shadow: 0 0 30px rgba(0, 247, 255, 0.8);
  transform: scale(1.05);
}
```

### Live Badge:
```css
@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
}

.live-badge {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  background: rgba(57, 255, 20, 0.1);
  border: 1px solid #39ff14;
  border-radius: 20px;
  padding: 4px 12px;
  color: #39ff14;
  font-size: 12px;
  font-weight: bold;
}

.live-badge::before {
  content: '';
  width: 8px;
  height: 8px;
  background: #39ff14;
  border-radius: 50%;
  animation: pulse 2s infinite;
}
```

---

## 🤖 Dale AI Integration Pattern

> **Deprecated — Dale "ask" (Milestone 6):** `POST /api/dale/conversations/ask/` no longer answers questions. It returns `deprecated: true` with `Deprecation: true` and `Sunset: Wed, 30 Jun 2027 00:00:00 GMT` headers and will be removed after that date. Use the **Business Assistant** instead: `POST /api/receptionist/businesses/{id}/agents/assistant/ask/` with `{"message": "..."}` (see `backend/project/docs/AGENTS.md`). It answers only from the business's real records. The other `/api/dale/` endpoints (insights, actions, learning, metrics, config) still work; changing `/api/dale/config/` needs the account owner or an admin.

```vue
<!-- components/dale/DaleChat.vue -->
<template>
  <div class="dale-chat-container glass-card">
    <!-- Animated AI Brain -->
    <div class="dale-brain">
      <lottie-player
        src="/lottie/ai-brain.json"
        background="transparent"
        speed="1"
        loop
        autoplay
      />
    </div>

    <!-- Chat Messages -->
    <div class="messages-container">
      <div
        v-for="msg in messages"
        :key="msg.id"
        :class="['message', msg.role === 'USER' ? 'user-message' : 'dale-message']"
      >
        <div class="message-content">{{ msg.message }}</div>
        <div class="message-time">{{ formatTime(msg.created_at) }}</div>
      </div>
    </div>

    <!-- Input -->
    <div class="chat-input">
      <input
        v-model="question"
        @keypress.enter="askDale"
        placeholder="Ask Dale anything..."
        class="neon-input"
      />
      <button @click="askDale" class="neon-button">
        <ArrowRightIcon class="w-5 h-5" />
      </button>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useDale } from '@/composables/useDale'

const { askDale: sendQuestion } = useDale()
const question = ref('')
const messages = ref([])

const askDale = async () => {
  if (!question.value.trim()) return
  
  // Add user message
  messages.value.push({
    id: Date.now(),
    role: 'USER',
    message: question.value,
    created_at: new Date()
  })
  
  // Get Dale's response
  const response = await sendQuestion(question.value)
  
  // Add Dale's response
  messages.value.push({
    id: Date.now() + 1,
    role: 'DALE',
    message: response.answer,
    created_at: new Date()
  })
  
  question.value = ''
}
</script>
```

---

## 📦 Package.json for Phase 3

```json
{
  "name": "leadgenius-frontend",
  "version": "1.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "vue": "^3.4.0",
    "vue-router": "^4.2.0",
    "pinia": "^2.1.0",
    "axios": "^1.6.0",
    "socket.io-client": "^4.6.0",
    "@lottiefiles/vue-lottie-player": "^1.0.0",
    "apexcharts": "^3.45.0",
    "vue3-apexcharts": "^1.4.0",
    "sortablejs": "^1.15.0",
    "vue-draggable-plus": "^0.2.0",
    "@heroicons/vue": "^2.1.0",
    "date-fns": "^3.0.0"
  },
  "devDependencies": {
    "@vitejs/plugin-vue": "^5.0.0",
    "vite": "^5.0.0",
    "tailwindcss": "^3.4.0",
    "autoprefixer": "^10.4.0",
    "postcss": "^8.4.0"
  }
}
```

---

## 🚀 Quick Start Commands

### 1. Create Vite + Vue 3 Project:
```bash
cd /Users/yigamatthew/Downloads/projects/LeadGenius
npm create vite@latest frontend -- --template vue
cd frontend
npm install
```

### 2. Install Dependencies:
```bash
npm install vue-router pinia axios socket.io-client
npm install @lottiefiles/vue-lottie-player apexcharts vue3-apexcharts
npm install sortablejs vue-draggable-plus @heroicons/vue date-fns
npm install -D tailwindcss autoprefixer postcss
npx tailwindcss init -p
```

### 3. Configure Tailwind for Cyberpunk:
```javascript
// tailwind.config.js
export default {
  content: ['./index.html', './src/**/*.{vue,js}'],
  theme: {
    extend: {
      colors: {
        'cyber-blue': '#00f7ff',
        'neon-pink': '#ff006e',
        'toxic-green': '#39ff14',
        'dark-bg': '#0f0f23',
        'dark-card': '#1a1a2e'
      },
      fontFamily: {
        'orbitron': ['Orbitron', 'sans-serif'],
        'inter': ['Inter', 'sans-serif']
      }
    }
  }
}
```

### 4. Start Development:
```bash
npm run dev
```

---

## ✅ Phase 3 Checklist

- [ ] Setup Vite + Vue 3 project
- [ ] Install and configure TailwindCSS
- [ ] Create cyberpunk theme styles
- [ ] Build common components (GlassCard, NeonButton, etc.)
- [ ] Implement Dale AI chat interface
- [ ] Build Dashboard with stats and activity feed
- [ ] Create Lead management table with filters
- [ ] Build drag-and-drop Campaign Builder
- [ ] Implement WebSocket for real-time updates
- [ ] Connect all API endpoints
- [ ] Add Lottie animations
- [ ] Test responsive design
- [ ] Optimize performance

---

## 📚 Resources

### Vue 3 Documentation:
- https://vuejs.org/guide/introduction.html
- https://router.vuejs.org/
- https://pinia.vuejs.org/

### TailwindCSS:
- https://tailwindcss.com/docs

### ApexCharts:
- https://apexcharts.com/docs/vue-charts/

### Lottie:
- https://lottiefiles.com/

---

## 🎯 Success Criteria for Phase 3

When complete, you should have:
1. ✅ Fully functional cyberpunk dashboard
2. ✅ Real-time Dale AI chat working
3. ✅ Lead management with all CRUD operations
4. ✅ Drag-and-drop campaign builder
5. ✅ WebSocket live activity feed
6. ✅ Responsive design (desktop + mobile)
7. ✅ All API endpoints integrated
8. ✅ Smooth animations and transitions

---

**Ready to start Phase 3?** Your backend is rock-solid and waiting! 🚀
