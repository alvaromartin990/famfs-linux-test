#!/bin/bash
#
# Basic FamFS Workflow Example
#
# This script demonstrates the complete workflow for a master node
# that creates a FamFS filesystem and writes data.
#

set -e

# Configuration
DAX_DEVICE=${DAX_DEVICE:-/dev/dax0.0}
MOUNT_POINT=${MOUNT_POINT:-/mnt/famfs}
NODE_ID="master1"

echo "=== FamFS Basic Workflow Example ==="
echo "DAX Device: $DAX_DEVICE"
echo "Mount Point: $MOUNT_POINT"
echo "Node ID: $NODE_ID"
echo ""

# Check if running as root
if [ "$EUID" -ne 0 ]; then
    echo "Error: This script must be run as root (sudo)"
    exit 1
fi

# Check if DAX device exists
if [ ! -e "$DAX_DEVICE" ]; then
    echo "Error: DAX device $DAX_DEVICE not found"
    echo "Available devices:"
    ls -l /dev/dax* 2>/dev/null || echo "  No DAX devices found"
    exit 1
fi

# Create mount point
echo "1. Creating mount point..."
mkdir -p "$MOUNT_POINT"

# Create filesystem
echo "2. Creating FamFS filesystem on $DAX_DEVICE..."
mkfs.famfs -f --loglen 16m "$DAX_DEVICE"

# Mount filesystem
echo "3. Mounting filesystem..."
famfs mount -F "$DAX_DEVICE" "$MOUNT_POINT"

# Create directory
echo "4. Creating directory structure..."
famfs mkdir -p "$MOUNT_POINT/data"

# Allocate files
echo "5. Allocating files..."
famfs creat -s 1M "$MOUNT_POINT/data/${NODE_ID}_output.dat"
famfs creat -s 4k "$MOUNT_POINT/data/${NODE_ID}_status.json"
famfs creat -s 512k "$MOUNT_POINT/data/shared_data.bin"

# List files
echo "6. Listing files..."
ls -lh "$MOUNT_POINT/data/"

# Write data using Python
echo "7. Writing test data..."
python3 << EOF
import mmap
import json
import time

# Write binary data
with open("$MOUNT_POINT/data/${NODE_ID}_output.dat", "r+b") as f:
    with mmap.mmap(f.fileno(), 0) as mm:
        test_data = b"Hello from $NODE_ID! This is test data. " * 100
        mm[:len(test_data)] = test_data
        mm.flush()

# Write JSON status
with open("$MOUNT_POINT/data/${NODE_ID}_status.json", "r+b") as f:
    with mmap.mmap(f.fileno(), 0) as mm:
        status = {
            "node_id": "$NODE_ID",
            "timestamp": time.time(),
            "status": "operational",
            "files_created": 3
        }
        json_data = json.dumps(status, indent=2).encode('utf-8')
        mm[:len(json_data)] = json_data
        mm.flush()

print("Data written successfully!")
EOF

# Flush cache
echo "8. Flushing cache for coherency..."
famfs flush "$MOUNT_POINT/data/${NODE_ID}_output.dat"
famfs flush "$MOUNT_POINT/data/${NODE_ID}_status.json"

# Read back and verify
echo "9. Reading back data..."
python3 << EOF
import mmap
import json

# Read binary data
with open("$MOUNT_POINT/data/${NODE_ID}_output.dat", "rb") as f:
    with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        data = mm[:200]
        print(f"  Binary data: {data[:80]}")

# Read JSON status
with open("$MOUNT_POINT/data/${NODE_ID}_status.json", "rb") as f:
    with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        json_str = mm[:].decode('utf-8').rstrip('\x00')
        status = json.loads(json_str)
        print(f"  Status: {status}")
EOF

echo ""
echo "=== Workflow Complete ==="
echo "Filesystem is mounted at: $MOUNT_POINT"
echo ""
echo "To unmount: sudo umount $MOUNT_POINT"
echo "To access from another node:"
echo "  1. Mount: sudo famfs mount -F $DAX_DEVICE $MOUNT_POINT"
echo "  2. Replay log: sudo famfs logplay $MOUNT_POINT"
echo "  3. Access files in $MOUNT_POINT/data/"
