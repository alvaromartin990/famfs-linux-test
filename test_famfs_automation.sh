#!/bin/bash
#
# FamFS Automation Test Suite
#
# This script tests the FamFS automation toolkit in various configurations.
# It simulates both master and client nodes on a single machine.
#
# Usage:
#   sudo ./test_famfs_automation.sh [dax_device] [mount_point]
#
# Example:
#   sudo ./test_famfs_automation.sh /dev/dax0.0 /mnt/famfs_test
#

set -e

# Configuration
DAX_DEVICE=${1:-/dev/dax0.0}
MOUNT_POINT=${2:-/mnt/famfs_test}
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Logging functions
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Cleanup function
cleanup() {
    log_info "Cleaning up..."

    # Unmount if mounted
    if mount | grep -q "$MOUNT_POINT"; then
        log_info "Unmounting $MOUNT_POINT..."
        umount "$MOUNT_POINT" 2>/dev/null || true
    fi

    # Remove mount point if empty
    if [ -d "$MOUNT_POINT" ] && [ -z "$(ls -A "$MOUNT_POINT")" ]; then
        rmdir "$MOUNT_POINT" 2>/dev/null || true
    fi
}

# Set up cleanup trap
trap cleanup EXIT

# Header
echo "========================================"
echo "  FamFS Automation Test Suite"
echo "========================================"
echo ""
log_info "Configuration:"
echo "  DAX Device: $DAX_DEVICE"
echo "  Mount Point: $MOUNT_POINT"
echo "  Script Dir: $SCRIPT_DIR"
echo ""

# Check prerequisites
log_info "Checking prerequisites..."

# Check if running as root
if [ "$EUID" -ne 0 ]; then
    log_error "This script must be run as root (sudo)"
    exit 1
fi

# Check if DAX device exists
if [ ! -e "$DAX_DEVICE" ]; then
    log_warning "DAX device $DAX_DEVICE not found"
    log_info "Available DAX devices:"
    ls -l /dev/dax* 2>/dev/null || echo "  No DAX devices found"
    log_error "Cannot proceed without DAX device"
    log_info "To simulate DAX device, you can use:"
    log_info "  - QEMU with NVDIMM"
    log_info "  - DAXCTL to create a devdax device from system-ram"
    exit 1
fi

# Check if famfs commands are available
for cmd in mkfs.famfs famfs; do
    if ! command -v $cmd &> /dev/null; then
        log_error "Command '$cmd' not found. Please install famfs user-space tools."
        exit 1
    fi
done

# Check if famfs kernel module is loaded
if ! lsmod | grep -q famfs; then
    log_warning "FamFS kernel module not loaded"
    log_info "Attempting to load famfs module..."
    if modprobe famfs 2>/dev/null; then
        log_success "Module loaded"
    else
        log_error "Failed to load famfs module. Please ensure it's compiled and available."
        exit 1
    fi
fi

log_success "Prerequisites OK"
echo ""

# Test 1: Build C library
echo "========================================"
echo "Test 1: Build C Helper Library"
echo "========================================"
log_info "Building libfamfs_mmap.so..."

cd "$SCRIPT_DIR"
if make -f Makefile.famfs clean && make -f Makefile.famfs libfamfs_mmap.so; then
    log_success "Library built successfully"
else
    log_error "Failed to build library"
    exit 1
fi
echo ""

# Test 2: Master node workflow
echo "========================================"
echo "Test 2: Master Node Workflow"
echo "========================================"
log_info "Testing master node operations..."

python3 "$SCRIPT_DIR/famfs_automation.py" \
    --mode master \
    --device "$DAX_DEVICE" \
    --mount "$MOUNT_POINT" \
    --node-id test_master \
    --bidirectional \
    --peer-nodes test_client1 test_client2 \
    --file-size 512k \
    --force \
    --no-cleanup

if [ $? -eq 0 ]; then
    log_success "Master node workflow completed"
else
    log_error "Master node workflow failed"
    exit 1
fi
echo ""

# Test 3: Verify files were created
echo "========================================"
echo "Test 3: Verify File Creation"
echo "========================================"
log_info "Checking created files..."

ls -lhR "$MOUNT_POINT"

if [ -f "$MOUNT_POINT/test_master_output.dat" ]; then
    log_success "Master output file exists"
else
    log_error "Master output file missing"
    exit 1
fi

if [ -f "$MOUNT_POINT/test_client1_output.dat" ]; then
    log_success "Client1 output file exists"
else
    log_error "Client1 output file missing"
    exit 1
fi

echo ""

# Test 4: Client node workflow
echo "========================================"
echo "Test 4: Client Node Workflow"
echo "========================================"
log_info "Testing client node operations..."

# Unmount first (simulate different node)
umount "$MOUNT_POINT"

python3 "$SCRIPT_DIR/famfs_automation.py" \
    --mode client \
    --device "$DAX_DEVICE" \
    --mount "$MOUNT_POINT" \
    --node-id test_client1 \
    --peer-nodes test_master test_client2 \
    --bidirectional \
    --wait 1 \
    --no-cleanup

if [ $? -eq 0 ]; then
    log_success "Client node workflow completed"
else
    log_error "Client node workflow failed"
    exit 1
fi
echo ""

# Test 5: Data integrity check
echo "========================================"
echo "Test 5: Data Integrity Check"
echo "========================================"
log_info "Verifying data can be read correctly..."

python3 << EOF
import mmap
import json

mount_point = "$MOUNT_POINT"

# Read master's data
try:
    with open(f"{mount_point}/test_master_output.dat", "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            data = mm[:100]
            if b"test_master" in data:
                print("✓ Master data contains expected content")
            else:
                print("✗ Master data verification failed")
                exit(1)
except Exception as e:
    print(f"✗ Failed to read master data: {e}")
    exit(1)

# Read master's status
try:
    with open(f"{mount_point}/test_master_status.json", "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            json_str = mm[:].decode('utf-8').rstrip('\x00')
            status = json.loads(json_str)
            if status.get("node_id") == "test_master":
                print("✓ Master status JSON valid")
            else:
                print("✗ Master status verification failed")
                exit(1)
except Exception as e:
    print(f"✗ Failed to read master status: {e}")
    exit(1)

# Read client's data
try:
    with open(f"{mount_point}/test_client1_output.dat", "rb") as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            data = mm[:100]
            if b"test_client1" in data:
                print("✓ Client data contains expected content")
            else:
                print("✗ Client data verification failed")
                exit(1)
except Exception as e:
    print(f"✗ Failed to read client data: {e}")
    exit(1)

print("✓ All data integrity checks passed")
EOF

if [ $? -eq 0 ]; then
    log_success "Data integrity verified"
else
    log_error "Data integrity check failed"
    exit 1
fi
echo ""

# Test 6: Python wrapper test
echo "========================================"
echo "Test 6: Python Wrapper Test"
echo "========================================"
log_info "Testing Python wrapper with C library..."

python3 << EOF
import sys
sys.path.insert(0, "$SCRIPT_DIR")

from famfs_mmap_wrapper import FamFSFile

mount_point = "$MOUNT_POINT"

# Test write
try:
    with FamFSFile(f"{mount_point}/test_master_output.dat", writable=True) as f:
        test_data = b"Python wrapper test successful! "
        f.write(test_data, offset=0)
        f.flush()
        print("✓ Python wrapper write successful")
except Exception as e:
    print(f"✗ Python wrapper write failed: {e}")
    exit(1)

# Test read
try:
    with FamFSFile(f"{mount_point}/test_master_output.dat") as f:
        data = f.read(size=100, offset=0)
        if b"Python wrapper test successful" in data:
            print("✓ Python wrapper read successful")
        else:
            print("✗ Python wrapper read verification failed")
            exit(1)
except Exception as e:
    print(f"✗ Python wrapper read failed: {e}")
    exit(1)

print("✓ Python wrapper test passed")
EOF

if [ $? -eq 0 ]; then
    log_success "Python wrapper test completed"
else
    log_error "Python wrapper test failed"
    exit 1
fi
echo ""

# Final summary
echo "========================================"
echo "  Test Suite Summary"
echo "========================================"
log_success "All tests passed!"
echo ""
log_info "Summary:"
echo "  ✓ C library built successfully"
echo "  ✓ Master node workflow working"
echo "  ✓ Client node workflow working"
echo "  ✓ File creation verified"
echo "  ✓ Data integrity maintained"
echo "  ✓ Python wrapper functional"
echo ""
log_info "Filesystem is still mounted at: $MOUNT_POINT"
log_info "To explore: ls -lhR $MOUNT_POINT"
log_info "To unmount: sudo umount $MOUNT_POINT"
echo ""
log_success "FamFS automation toolkit is working correctly!"
