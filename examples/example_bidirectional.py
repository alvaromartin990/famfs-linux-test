#!/usr/bin/env python3
"""
Bidirectional Communication Example

This example demonstrates how two nodes can communicate bidirectionally
through FamFS shared memory. Each node writes to its own files and reads
from the other node's files.

Usage:
    # On Node 1 (run as root):
    sudo ./example_bidirectional.py --node-id node1 --peer-id node2

    # On Node 2 (run as root):
    sudo ./example_bidirectional.py --node-id node2 --peer-id node1
"""

import argparse
import mmap
import json
import time
import os
import sys
from pathlib import Path

# Default configuration
DEFAULT_MOUNT = "/mnt/famfs"


def write_message(filepath, message):
    """Write a message to a file using mmap"""
    try:
        with open(filepath, "r+b") as f:
            with mmap.mmap(f.fileno(), 0) as mm:
                data = message.encode('utf-8')
                mm[:len(data)] = data
                mm.flush()
        return True
    except Exception as e:
        print(f"Error writing to {filepath}: {e}")
        return False


def read_message(filepath, max_size=1024):
    """Read a message from a file using mmap"""
    try:
        with open(filepath, "rb") as f:
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                data = mm[:max_size]
                message = data.decode('utf-8', errors='ignore').rstrip('\x00')
                return message
    except Exception as e:
        print(f"Error reading from {filepath}: {e}")
        return None


def write_status(filepath, node_id, iteration, timestamp):
    """Write status information as JSON"""
    status = {
        "node_id": node_id,
        "iteration": iteration,
        "timestamp": timestamp,
        "status": "active"
    }

    try:
        with open(filepath, "r+b") as f:
            with mmap.mmap(f.fileno(), 0) as mm:
                json_data = json.dumps(status, indent=2).encode('utf-8')
                mm[:len(json_data)] = json_data
                mm.flush()
        return True
    except Exception as e:
        print(f"Error writing status to {filepath}: {e}")
        return False


def read_status(filepath):
    """Read status information as JSON"""
    try:
        with open(filepath, "rb") as f:
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                json_str = mm[:].decode('utf-8', errors='ignore').rstrip('\x00')
                return json.loads(json_str)
    except Exception as e:
        print(f"Error reading status from {filepath}: {e}")
        return None


def main():
    parser = argparse.ArgumentParser(
        description="FamFS Bidirectional Communication Example"
    )
    parser.add_argument(
        "--node-id",
        required=True,
        help="ID of this node (e.g., node1)"
    )
    parser.add_argument(
        "--peer-id",
        required=True,
        help="ID of peer node (e.g., node2)"
    )
    parser.add_argument(
        "--mount",
        default=DEFAULT_MOUNT,
        help=f"Mount point (default: {DEFAULT_MOUNT})"
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=5,
        help="Number of communication iterations (default: 5)"
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Interval between iterations in seconds (default: 2.0)"
    )

    args = parser.parse_args()

    # Check if running as root
    if os.geteuid() != 0:
        print("Error: This script must be run as root (sudo)")
        sys.exit(1)

    # Check if mount point exists and is mounted
    mount_path = Path(args.mount)
    if not mount_path.exists():
        print(f"Error: Mount point {args.mount} does not exist")
        sys.exit(1)

    # File paths
    data_dir = mount_path / "data"
    my_output = data_dir / f"{args.node_id}_output.dat"
    my_status = data_dir / f"{args.node_id}_status.json"
    peer_output = data_dir / f"{args.peer_id}_output.dat"
    peer_status = data_dir / f"{args.peer_id}_status.json"

    # Check if files exist
    for filepath in [my_output, my_status]:
        if not filepath.exists():
            print(f"Error: Required file {filepath} does not exist")
            print(f"Make sure the master node allocated files for {args.node_id}")
            sys.exit(1)

    print(f"=== FamFS Bidirectional Communication ===")
    print(f"Node ID: {args.node_id}")
    print(f"Peer ID: {args.peer_id}")
    print(f"Mount: {args.mount}")
    print(f"Iterations: {args.iterations}")
    print()

    # Communication loop
    for i in range(args.iterations):
        iteration = i + 1
        timestamp = time.time()

        print(f"--- Iteration {iteration}/{args.iterations} ---")

        # Write our message
        my_message = (
            f"Message from {args.node_id} - "
            f"Iteration {iteration} at {time.ctime(timestamp)}"
        )
        print(f"  Writing: {my_message[:60]}...")
        if write_message(str(my_output), my_message):
            print(f"    ✓ Message written to {my_output.name}")
        else:
            print(f"    ✗ Failed to write message")

        # Write our status
        print(f"  Writing status...")
        if write_status(str(my_status), args.node_id, iteration, timestamp):
            print(f"    ✓ Status written to {my_status.name}")
        else:
            print(f"    ✗ Failed to write status")

        # Flush cache (simulated - in practice use famfs flush command)
        print(f"  Flushing cache...")
        os.system(f"famfs flush {my_output} {my_status} 2>/dev/null")

        # Read peer's message
        print(f"  Reading peer's message...")
        if peer_output.exists():
            peer_message = read_message(str(peer_output))
            if peer_message:
                print(f"    Peer says: {peer_message[:60]}...")
            else:
                print(f"    (Peer message empty or not yet written)")
        else:
            print(f"    (Waiting for peer's file {peer_output.name})")

        # Read peer's status
        print(f"  Reading peer's status...")
        if peer_status.exists():
            peer_status_data = read_status(str(peer_status))
            if peer_status_data:
                print(f"    Peer status: {json.dumps(peer_status_data, indent=8)}")
            else:
                print(f"    (Peer status empty or not yet written)")
        else:
            print(f"    (Waiting for peer's file {peer_status.name})")

        print()

        # Wait before next iteration
        if iteration < args.iterations:
            time.sleep(args.interval)

    print("=== Communication Complete ===")
    print(f"Sent {args.iterations} messages to {args.peer_id}")
    print(f"Files remain in {data_dir}")


if __name__ == "__main__":
    main()
