# Python Utilities

Collection of Python utility scripts for development and maintenance.

## Unified Application Launcher

### run_react.py

**Purpose:** Start backend + frontend together in a single process

**Usage:**
```bash
python run_react.py
```

**What it does:**
1. Starts FastAPI backend on port 8000 (from .env `COORD_PORT`)
2. Starts React dev server on port 3000 (from .env `REACT_PORT`)
3. Provides graceful shutdown with `Ctrl+C`
4. Logs both services to console

**Configuration (.env):**
```bash
COORD_PORT=8000           # Backend port
REACT_PORT=3000           # Frontend port
COORD_URL=http://127.0.0.1:8000  # Backend URL for frontend
```

**When to use:**
- Local development (recommended)
- Testing full-stack changes
- Quick demo/prototype sessions

**When NOT to use:**
- Production (use Docker instead)
- Debugging single service (use `uvicorn` or `npm start:dev`)
- CI/CD pipelines (use dedicated commands)

## Docker Maintenance

### cleanup_orphan_containers.py

**Purpose:** Remove orphaned Docker containers and networks

**Usage:**
```bash
python cleanup_orphan_containers.py
```

**What it does:**
- Identifies stopped MCP containers
- Removes orphaned networks
- Cleans up dangling volumes
- Preserves active containers

**When to use:**
- After many dev sessions with MCP servers
- "Network not found" errors
- Disk space cleanup
- Before production deployment

**Import example:**
```python
from cleanup_orphan_containers import clean_orphans, list_orphans

# List orphaned containers
orphans = list_orphans(project_prefix="nephilim")

# Clean up
removed = clean_orphans(dry_run=False)
```

## Best Practices

### Running Scripts

**From project root:**
```bash
# Correct
python scripts/utils/run_react.py

# Incorrect (old path)
python run_react.py  # ❌ File not found
```

**From scripts/utils/ directory:**
```bash
cd scripts/utils
python run_react.py  # ✅ Works
```

## Related Documentation

- [../../CLAUDE.md](../../CLAUDE.md) - Development commands
- [../../docs/development/TESTING_GUIDE.md](../../docs/development/TESTING_GUIDE.md) - Testing guide
- [../../README.md](../../README.md) - Project overview
