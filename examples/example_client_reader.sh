#!/bin/bash
#
# Client Reader Example
#
# This script demonstrates how a client node mounts the FamFS filesystem
# and reads data created by the master node.
#

set -e

# Configuration
DAX_DEVICE=${DAX_DEVICE:-/dev/dax0.0}
MOUNT_POINT=${MOUNT_POINT:-/mnt/famfs}
NODE_ID="client1"
PEER_NODE="master1"

echo "=== FamFS Client Reader Example ==="
echo "DAX Device: $DAX_DEVICE"
echo "Mount Point: $MOUNT_POINT"
echo "Node ID: $NODE_ID"
echo "Peer Node: $PEER_NODE"
echo ""

# Check if running as root
if [ "$EUID" -ne 0 ]; then
    echo "Error: This script must be run as root (sudo)"
    exit 1
fi

# Check if DAX device exists
if [ ! -e "$DAX_DEVICE" ]; then
    echo "Error: DAX device $DAX_DEVICE not found"
    exit 1
fi

# Create mount point
echo "1. Creating mount point..."
mkdir -p "$MOUNT_POINT"

# Check if already mounted
if mount | grep -q "$MOUNT_POINT"; then
    echo "Warning: $MOUNT_POINT already mounted, unmounting first..."
    umount "$MOUNT_POINT"
fi

# Mount filesystem
echo "2. Mounting filesystem (read-only initially)..."
famfs mount -F "$DAX_DEVICE" "$MOUNT_POINT"

# Replay metadata log to discover files
echo "3. Replaying metadata log to discover files..."
famfs logplay "$MOUNT_POINT"

# List discovered files
echo "4. Discovered files:"
ls -lhR "$MOUNT_POINT/"

# Read data from peer node
echo ""
echo "5. Reading data from peer node ($PEER_NODE)..."
python3 << EOF
import mmap
import json
import os

mount_point = "$MOUNT_POINT"
peer_node = "$PEER_NODE"

# Try to read peer's output file
output_file = f"{mount_point}/data/{peer_node}_output.dat"
if os.path.exists(output_file):
    print(f"  Reading {output_file}...")
    with open(output_file, "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            data = mm[:300]
            print(f"    Content: {data[:150]}")
            print(f"    Size: {len(mm)} bytes")
else:
    print(f"  Warning: {output_file} not found")

# Try to read peer's status file
status_file = f"{mount_point}/data/{peer_node}_status.json"
if os.path.exists(status_file):
    print(f"  Reading {status_file}...")
    with open(status_file, "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            json_str = mm[:].decode('utf-8').rstrip('\x00')
            try:
                status = json.loads(json_str)
                print(f"    Status: {json.dumps(status, indent=6)}")
            except json.JSONDecodeError as e:
                print(f"    Warning: Could not parse JSON: {e}")
else:
    print(f"  Warning: {status_file} not found")

# Read shared data
shared_file = f"{mount_point}/data/shared_data.bin"
if os.path.exists(shared_file):
    print(f"  Reading {shared_file}...")
    with open(shared_file, "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            # Just check if we can access it
            size = len(mm)
            print(f"    Size: {size} bytes")
            if size > 0:
                sample = mm[:min(100, size)]
                print(f"    Sample: {sample[:50]}")
else:
    print(f"  Warning: {shared_file} not found")
EOF

echo ""
echo "=== Client Read Complete ==="
echo ""
echo "To unmount: sudo umount $MOUNT_POINT"
echo ""
echo "To write as a client (bidirectional mode):"
echo "  1. Ensure the master allocated files for this node"
echo "  2. Use mmap with PROT_WRITE to write to your node's files"
echo "  3. Call famfs flush after writing"
