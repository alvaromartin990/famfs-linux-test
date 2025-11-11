# FamFS Shared Memory Automation

This directory contains automation tools for working with FamFS (Fabric-Attached Memory File System), a specialized fs-dax file system designed for CXL-based shared/disaggregated memory.

## Overview

FamFS allows multiple hosts to mount the same filesystem from the same shared memory, enabling applications to access CXL memory through standard file operations and memory-mapping (mmap). This provides:

- **Direct Memory Access**: Files map directly to physical CXL memory with no page cache involvement
- **Multi-Host Sharing**: Multiple nodes can access the same data in shared memory
- **Standard POSIX Interface**: Applications use regular file operations and mmap() calls
- **Memory Speed**: Full CXL memory bandwidth without filesystem overhead

## Components

### 1. Main Automation Script (`famfs_automation.py`)

Python-based orchestration tool that automates the complete FamFS workflow for multi-node scenarios.

**Features:**
- Master node setup (create filesystem, allocate files, write data)
- Client node operations (mount, discover files, read data)
- Bidirectional communication (each node writes to its own files)
- Memory-mapped I/O using Python's mmap module
- Structured data handling (JSON over shared memory)
- Automatic cache coherency management

### 2. C Helper Library (`famfs_mmap_helper.c`)

Low-level C library providing efficient memory-mapped operations for FamFS files.

**API Functions:**
- `famfs_mmap_open()` - Open and memory-map a file
- `famfs_mmap_close()` - Unmap and close a file
- `famfs_mmap_read()` - Read from mapped memory
- `famfs_mmap_write()` - Write to mapped memory
- `famfs_cache_flush()` - Flush processor cache for coherency
- `famfs_get_pointer()` - Get direct pointer to mapped memory

### 3. Python Wrapper (`famfs_mmap_wrapper.py`)

Pythonic interface to the C helper library using ctypes.

**Usage:**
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

## Quick Start

### Prerequisites

1. **FamFS Kernel Module**: Ensure the famfs kernel module is loaded
2. **FamFS User Tools**: Install famfs CLI tools (mkfs.famfs, famfs mount, etc.)
3. **DAX Device**: A /dev/dax device representing shared CXL memory

### Basic Workflow

#### Master Node

```bash
# Create and mount filesystem, allocate files, write data
sudo python3 famfs_automation.py \
    --mode master \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node1 \
    --force
```

#### Client Node

```bash
# Mount filesystem, discover files, read data
sudo python3 famfs_automation.py \
    --mode client \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node2 \
    --peer-nodes node1
```

### Bidirectional Communication

For scenarios where both nodes need to write:

**Node 1 (Master):**
```bash
sudo python3 famfs_automation.py \
    --mode master \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node1 \
    --bidirectional \
    --peer-nodes node2 \
    --no-cleanup
```

**Node 2 (Client):**
```bash
sudo python3 famfs_automation.py \
    --mode client \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node2 \
    --peer-nodes node1 \
    --bidirectional \
    --wait 5
```

## Detailed Usage

### Master Node Operations

The master node is responsible for:

1. **Creating the Filesystem**
   ```bash
   mkfs.famfs --loglen 16m /dev/dax0.0
   ```

2. **Mounting**
   ```bash
   famfs mount /dev/dax0.0 /mnt/famfs
   ```

3. **Allocating Files**
   ```bash
   famfs creat -s 1M /mnt/famfs/node1_output.dat
   famfs creat -s 4k /mnt/famfs/node1_status.json
   ```

4. **Writing Data via mmap**
   ```python
   import mmap
   with open("/mnt/famfs/node1_output.dat", "r+b") as f:
       with mmap.mmap(f.fileno(), 0) as mm:
           mm[:100] = b"Hello from node1!"
           mm.flush()
   ```

5. **Flushing Cache for Coherency**
   ```bash
   famfs flush /mnt/famfs/node1_output.dat
   ```

### Client Node Operations

The client node:

1. **Mounts the Shared Filesystem**
   ```bash
   famfs mount /dev/dax0.0 /mnt/famfs
   ```

2. **Discovers Files via Log Replay**
   ```bash
   famfs logplay /mnt/famfs
   ```

3. **Reads Data via mmap**
   ```python
   import mmap
   with open("/mnt/famfs/node1_output.dat", "rb") as f:
       with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
           data = mm[:100]
           print(data)
   ```

4. **Writes to Own Files (Bidirectional Mode)**
   ```python
   with open("/mnt/famfs/node2_output.dat", "r+b") as f:
       with mmap.mmap(f.fileno(), 0) as mm:
           mm[:100] = b"Hello from node2!"
           mm.flush()
   ```

## Building the C Library

```bash
# Compile as shared library
gcc -shared -fPIC -o libfamfs_mmap.so famfs_mmap_helper.c

# Or compile standalone test program
gcc -DFAMFS_MMAP_STANDALONE -o famfs_mmap_test famfs_mmap_helper.c

# Test
./famfs_mmap_test /mnt/famfs/testfile.dat
```

## Architecture

### File Allocation Model

FamFS requires pre-allocation of files. Files cannot grow dynamically:

```
1. Master allocates file with specific size
2. Kernel receives extent information via ioctl
3. File maps to physical memory regions on DAX device
4. All nodes see the same file mapping to same memory
```

### Metadata Management

- **Superblock**: Contains filesystem metadata
- **Log**: Append-only log of file operations
- **Extents**: Map file offsets to physical memory

Metadata is managed by user space and distributed via the log.

### Cache Coherency

**Important:** FamFS maintains coherency for its own metadata only. Applications must handle cache coherency for data:

1. **Writer Side:**
   - Write data via mmap
   - Call `msync()` to flush writes
   - Use `famfs flush` for explicit cache flush

2. **Reader Side:**
   - May need to invalidate local cache
   - Use appropriate memory barriers
   - Coordinate with writers at application level

## Multi-Host Access Patterns

### Serial Sharing
Only one host accesses a file at a time:
```
Node1: Write to file A → flush
Node2: Read from file A
```

### Read-Only Sharing
Multiple hosts read simultaneously:
```
Node1: Read from file A
Node2: Read from file A (simultaneously)
```

### Bidirectional (Own-File Pattern)
Each node writes to its own files, reads from others:
```
Node1: Write to node1_output.dat, Read from node2_output.dat
Node2: Write to node2_output.dat, Read from node1_output.dat
```

This avoids write conflicts while enabling communication.

## Command-Line Options

### famfs_automation.py

```
--mode {master,client}     Operation mode (required)
--device DEVICE            DAX device path (required)
--mount MOUNT              Mount point directory (required)
--node-id NODE_ID          Unique node identifier (default: node1)
--peer-nodes NODE [...]    IDs of peer nodes to interact with
--bidirectional            Enable bidirectional mode
--file-size SIZE           Size of allocated files (default: 1M)
--force                    Force filesystem creation (master)
--no-cleanup               Don't unmount after completion
--wait SECONDS             Wait time before client reads (default: 2)
--verbose                  Enable verbose logging
```

## Examples

### Example 1: Simple Master-Client

**Master creates filesystem and writes data:**
```bash
sudo python3 famfs_automation.py \
    --mode master \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id master1 \
    --file-size 4M \
    --force
```

**Client reads data:**
```bash
sudo python3 famfs_automation.py \
    --mode client \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id client1 \
    --peer-nodes master1
```

### Example 2: Three-Node Collaboration

**Master:**
```bash
sudo python3 famfs_automation.py \
    --mode master \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node1 \
    --bidirectional \
    --peer-nodes node2 node3 \
    --no-cleanup
```

**Client 1:**
```bash
sudo python3 famfs_automation.py \
    --mode client \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node2 \
    --peer-nodes node1 node3 \
    --bidirectional \
    --wait 5
```

**Client 2:**
```bash
sudo python3 famfs_automation.py \
    --mode client \
    --device /dev/dax0.0 \
    --mount /mnt/famfs \
    --node-id node3 \
    --peer-nodes node1 node2 \
    --bidirectional \
    --wait 5
```

### Example 3: Using Python Wrapper Directly

```python
from famfs_mmap_wrapper import FamFSFile
import json
import time

# Node 1: Write data
with FamFSFile("/mnt/famfs/shared_config.json", writable=True) as f:
    config = {"version": "1.0", "timestamp": time.time()}
    data = json.dumps(config).encode('utf-8')
    f.write(data)
    f.flush()

# Node 2: Read data
with FamFSFile("/mnt/famfs/shared_config.json") as f:
    data = f.read()
    config = json.loads(data.decode('utf-8').rstrip('\x00'))
    print(config)
```

## Troubleshooting

### Device Not Found
```
Error: /dev/dax0.0 not found
```
**Solution:** Ensure DAX device is configured. Check with `ls /dev/dax*`

### Permission Denied
```
Error: Permission denied
```
**Solution:** Run with sudo or ensure proper permissions on DAX device

### Mount Failed
```
Error: famfs mount failed
```
**Solution:**
- Check if filesystem was created with mkfs.famfs
- Ensure famfs kernel module is loaded: `lsmod | grep famfs`
- Check if already mounted: `mount | grep famfs`

### File Not Visible on Client
```
Error: File not found
```
**Solution:** Run `famfs logplay /mnt/famfs` to replay metadata log

### Library Not Found
```
Error: Could not find libfamfs_mmap.so
```
**Solution:** Compile the C helper library first:
```bash
gcc -shared -fPIC -o libfamfs_mmap.so famfs_mmap_helper.c
```

## Performance Considerations

1. **Pre-allocation**: Allocate appropriately sized files upfront
2. **Alignment**: Large files benefit from aligned access
3. **Cache Management**: Use `famfs flush` judiciously
4. **Batching**: Batch writes before flushing for better performance
5. **Memory Bandwidth**: Take advantage of CXL's high bandwidth

## Further Reading

- FamFS Kernel Documentation: `Documentation/filesystems/famfs.rst`
- FamFS User Space Tools: https://github.com/cxl-micron-reskit/famfs
- CXL Specification: https://www.computeexpresslink.org/

## License

This automation toolkit follows the same license as the FamFS project (GPL-2.0).

## Contributing

Contributions are welcome! Please ensure:
- Code follows existing style
- Documentation is updated
- Tests are included for new features
