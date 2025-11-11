# FamFS Automation - Quick Start Guide

This is a quick start guide for the FamFS shared memory automation toolkit.

## What You Get

This automation toolkit provides everything you need to work with FamFS shared memory:

1. **`famfs_automation.py`** - Main orchestration script for master/client workflows
2. **`famfs_mmap_helper.c`** - C library for efficient mmap operations
3. **`famfs_mmap_wrapper.py`** - Python wrapper for the C library
4. **`examples/`** - Complete usage examples
5. **`Makefile.famfs`** - Build system for C components
6. **`test_famfs_automation.sh`** - Comprehensive test suite

## Quick Start (5 Minutes)

### Prerequisites

- FamFS kernel module loaded (`modprobe famfs`)
- FamFS CLI tools installed (`mkfs.famfs`, `famfs`)
- DAX device available (e.g., `/dev/dax0.0`)
- Python 3.6+
- GCC compiler

### Step 1: Build the C Library

```bash
make -f Makefile.famfs
```

This creates `libfamfs_mmap.so` in the current directory.

### Step 2: Run Master Node

```bash
sudo ./famfs_automation.py \
    --mode master \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node1 \
    --force
```

This will:
- Create a FamFS filesystem on `/dev/dax0.0`
- Mount it at `/mnt/famfs`
- Allocate files for node1
- Write test data
- Leave filesystem mounted

### Step 3: Run Client Node

In another terminal or on another host with access to the same DAX device:

```bash
sudo ./famfs_automation.py \
    --mode client \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node2 \
    --peer-nodes node1
```

This will:
- Mount the same filesystem
- Discover files created by master
- Read data from node1
- Display the results

### Step 4: Try Bidirectional Communication

**On Node 1:**
```bash
sudo ./famfs_automation.py \
    --mode master \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node1 \
    --bidirectional \
    --peer-nodes node2 \
    --no-cleanup
```

**On Node 2:**
```bash
sudo ./famfs_automation.py \
    --mode client \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node2 \
    --peer-nodes node1 \
    --bidirectional
```

Now both nodes can read and write!

## Example Scripts

### Basic Workflow
```bash
sudo ./examples/example_basic_workflow.sh
```

### Client Reader
```bash
sudo ./examples/example_client_reader.sh
```

### Bidirectional Communication
```bash
# Node 1
sudo ./examples/example_bidirectional.py --node-id node1 --peer-id node2

# Node 2
sudo ./examples/example_bidirectional.py --node-id node2 --peer-id node1
```

## Testing

Run the comprehensive test suite:

```bash
sudo ./test_famfs_automation.sh /dev/dax0.0 /mnt/famfs_test
```

This tests all components and verifies everything works correctly.

## Using in Your Code

### Python (Pure)

```python
import mmap

# Write
with open("/mnt/famfs/myfile.dat", "r+b") as f:
    with mmap.mmap(f.fileno(), 0) as mm:
        mm[:100] = b"Hello FamFS!"
        mm.flush()

# Read
with open("/mnt/famfs/myfile.dat", "rb") as f:
    with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        data = mm[:100]
```

### Python (With C Library)

```python
from famfs_mmap_wrapper import FamFSFile

# Write
with FamFSFile("/mnt/famfs/myfile.dat", writable=True) as f:
    f.write(b"Hello FamFS!")
    f.flush()

# Read
with FamFSFile("/mnt/famfs/myfile.dat") as f:
    data = f.read(size=100)
```

### C

```c
#include "famfs_mmap_helper.c"

famfs_mmap_handle_t handle;
famfs_mmap_open("/mnt/famfs/myfile.dat", 1, &handle);

char data[] = "Hello FamFS!";
famfs_mmap_write(&handle, 0, data, sizeof(data));
famfs_cache_flush(&handle, 0, sizeof(data));

famfs_mmap_close(&handle);
```

## Common Workflows

### Data Sharing (Read-Only)

1. Master creates files and writes data
2. Master flushes cache
3. Clients mount and read data
4. No coordination needed for read-only access

### Producer-Consumer

1. Master allocates files for producer and consumer
2. Producer writes data, flushes, updates flag
3. Consumer polls flag, reads when ready
4. Application-level synchronization required

### Multi-Writer (Own-File Pattern)

1. Master allocates files: `node1.dat`, `node2.dat`, `node3.dat`
2. Each node writes only to its own file
3. Each node reads from other nodes' files
4. No write conflicts, simple coordination

## Troubleshooting

### "Device not found"
```bash
ls -l /dev/dax*
```
Ensure DAX device exists. You may need to configure CXL or use ndctl/daxctl.

### "Module not loaded"
```bash
sudo modprobe famfs
```

### "Command not found"
Install famfs user-space tools from: https://github.com/cxl-micron-reskit/famfs

### "Permission denied"
Run with `sudo` or ensure proper permissions on DAX device.

### "Library not found"
```bash
make -f Makefile.famfs
export LD_LIBRARY_PATH=$PWD:$LD_LIBRARY_PATH
```

## Next Steps

1. Read `FAMFS_AUTOMATION_README.md` for detailed documentation
2. Explore examples in `examples/` directory
3. Check FamFS kernel docs: `Documentation/filesystems/famfs.rst`
4. Visit user-space repo: https://github.com/cxl-micron-reskit/famfs

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────┐
│                    Node 1 (Master)                      │
│  ┌──────────────────────────────────────────────────┐  │
│  │ famfs_automation.py (Master Mode)                │  │
│  │  ├─ mkfs.famfs /dev/dax0.0                       │  │
│  │  ├─ famfs mount /dev/dax0.0 /mnt/famfs           │  │
│  │  ├─ famfs creat -s 1M node1_output.dat           │  │
│  │  └─ mmap + write data                            │  │
│  └──────────────────────────────────────────────────┘  │
│                         │                               │
│                         ▼                               │
│  ┌──────────────────────────────────────────────────┐  │
│  │         FamFS Kernel Module                      │  │
│  │         (File operations, iomap, DAX)            │  │
│  └──────────────────────────────────────────────────┘  │
│                         │                               │
└─────────────────────────┼───────────────────────────────┘
                          │
                          ▼
         ┌────────────────────────────────────┐
         │     Shared CXL Memory              │
         │     /dev/dax0.0                    │
         │  ┌──────────────────────────────┐  │
         │  │ Superblock │ Log │ Files     │  │
         │  └──────────────────────────────┘  │
         └────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────┼───────────────────────────────┐
│                         │                               │
│  ┌──────────────────────────────────────────────────┐  │
│  │         FamFS Kernel Module                      │  │
│  │         (File operations, iomap, DAX)            │  │
│  └──────────────────────────────────────────────────┘  │
│                         │                               │
│                         ▼                               │
│  ┌──────────────────────────────────────────────────┐  │
│  │ famfs_automation.py (Client Mode)                │  │
│  │  ├─ famfs mount /dev/dax0.0 /mnt/famfs           │  │
│  │  ├─ famfs logplay /mnt/famfs                     │  │
│  │  └─ mmap + read data                             │  │
│  └──────────────────────────────────────────────────┘  │
│                    Node 2 (Client)                      │
└─────────────────────────────────────────────────────────┘
```

## Features Checklist

- ✅ Master node filesystem creation
- ✅ Client node mounting and discovery
- ✅ Memory-mapped I/O (Python & C)
- ✅ Bidirectional communication
- ✅ Cache coherency management
- ✅ Structured data (JSON) support
- ✅ Multi-node support
- ✅ Example scripts
- ✅ Comprehensive testing
- ✅ Error handling
- ✅ Documentation

## Support

For issues or questions:
- Check `FAMFS_AUTOMATION_README.md` for detailed docs
- Review `Documentation/filesystems/famfs.rst` for kernel details
- Visit https://github.com/cxl-micron-reskit/famfs for user-space tools
- Run `./test_famfs_automation.sh` to verify your setup
