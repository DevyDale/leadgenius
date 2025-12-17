# Git Workflow - LeadGenius

## Quick Reference

### Current Setup
- **Branch Structure**: `main` (stable) + `dev` (development)
- **Current Branch**: Check with `git branch`
- **Repository Status**: Active ✅

### For Claude AI Development

#### 1. Start Working (Switch to dev branch)
```bash
git checkout dev
```

#### 2. Check Status
```bash
git status
```

#### 3. Add Changes
```bash
git add .
# or add specific files
git add path/to/file
```

#### 4. Commit Changes
```bash
git commit -m "Description of what changed"
```

#### 5. View History
```bash
git log --oneline -10
```

### Merging to Main (After Testing)

```bash
# Switch to main
git checkout main

# Merge dev into main
git merge dev

# Switch back to dev for continued work
git checkout dev
```

### Useful Commands

```bash
# See all branches
git branch -a

# See what changed
git diff

# Undo uncommitted changes
git checkout -- filename

# View commit history
git log
```

### Project Structure
```
LeadGenius/
├── backend/
│   └── project/
│       ├── manage.py
│       ├── requirements.txt
│       ├── accounts/
│       ├── campaign/
│       ├── interaction/
│       └── lead/
├── README.md
├── .gitignore
└── GIT_WORKFLOW.md (this file)
```

### Related Documentation
- See `/Users/yigamatthew/Downloads/projects/PROJECTS_OVERVIEW.md` for all projects
- See `/Users/yigamatthew/Downloads/projects/GIT_CONSOLIDATION_COMPLETE.md` for setup details
