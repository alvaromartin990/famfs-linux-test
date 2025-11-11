#!/usr/bin/env python3
"""
FamFS Shared Memory Automation Script

This script automates the workflow for FamFS (Fabric-Attached Memory File System),
enabling multiple hosts to share CXL memory through a filesystem abstraction.

Usage:
    Master node: ./famfs_automation.py --mode master --device /dev/dax0.0 --mount /mnt/famfs
    Client node: ./famfs_automation.py --mode client --device /dev/dax0.0 --mount /mnt/famfs

Features:
    - Master node: Creates filesystem, mounts, allocates files, writes data
    - Client node: Mounts filesystem, discovers files, reads data, can write when needed
    - Bidirectional: Each node has its own files for writing, reads from peer nodes
"""

import argparse
import os
import sys
import subprocess
import time
import mmap
import struct
import json
from pathlib import Path
from typing import Optional, List, Dict
import logging

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class FamFSError(Exception):
    """Base exception for FamFS operations"""
    pass


class FamFSManager:
    """
    Manager class for FamFS operations including filesystem creation,
    mounting, file allocation, and memory-mapped access.
    """

    def __init__(self, device: str, mount_point: str, node_id: str = "node1"):
        """
        Initialize FamFS manager.

        Args:
            device: DAX device path (e.g., /dev/dax0.0)
            mount_point: Mount point directory (e.g., /mnt/famfs)
            node_id: Unique identifier for this node
        """
        self.device = device
        self.mount_point = mount_point
        self.node_id = node_id
        self.is_mounted = False

        # Ensure mount point exists
        Path(mount_point).mkdir(parents=True, exist_ok=True)

    def run_command(self, cmd: List[str], check: bool = True) -> subprocess.CompletedProcess:
        """
        Execute a shell command and return the result.

        Args:
            cmd: Command as list of strings
            check: Whether to raise exception on non-zero exit

        Returns:
            CompletedProcess instance
        """
        logger.info(f"Executing: {' '.join(cmd)}")
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=check
            )
            if result.stdout:
                logger.debug(f"stdout: {result.stdout}")
            if result.stderr:
                logger.debug(f"stderr: {result.stderr}")
            return result
        except subprocess.CalledProcessError as e:
            logger.error(f"Command failed: {e.stderr}")
            raise FamFSError(f"Command failed: {' '.join(cmd)}") from e

    def create_filesystem(self, loglen: str = "8m", force: bool = False):
        """
        Create a FamFS filesystem on the DAX device (Master only).

        Args:
            loglen: Size of the metadata log (default: 8m)
            force: Override existing filesystem
        """
        logger.info(f"Creating FamFS filesystem on {self.device}")

        cmd = ["mkfs.famfs"]
        if force:
            cmd.append("-f")
        cmd.extend(["--loglen", loglen, self.device])

        self.run_command(cmd)
        logger.info("Filesystem created successfully")

    def mount_filesystem(self, use_kernel: bool = True, readonly: bool = False):
        """
        Mount the FamFS filesystem.

        Args:
            use_kernel: Use kernel module (True) or FUSE (False)
            readonly: Mount in read-only mode (for clients)
        """
        logger.info(f"Mounting {self.device} at {self.mount_point}")

        # Check if already mounted
        result = self.run_command(["mount"], check=False)
        if self.mount_point in result.stdout:
            logger.warning(f"{self.mount_point} already mounted")
            self.is_mounted = True
            return

        cmd = ["famfs", "mount"]
        if use_kernel:
            cmd.append("-F")  # Use kernel module
        cmd.extend([self.device, self.mount_point])

        self.run_command(cmd)
        self.is_mounted = True
        logger.info("Filesystem mounted successfully")

    def unmount_filesystem(self):
        """Unmount the FamFS filesystem."""
        if not self.is_mounted:
            logger.warning("Filesystem not mounted")
            return

        logger.info(f"Unmounting {self.mount_point}")
        self.run_command(["umount", self.mount_point])
        self.is_mounted = False
        logger.info("Filesystem unmounted successfully")

    def create_file(self, filename: str, size: str, randomize: bool = False, seed: int = 42):
        """
        Create and allocate a FamFS file (Master only).

        Args:
            filename: Name of the file to create
            size: Size specification (e.g., "256M", "1G")
            randomize: Fill with random data
            seed: Random seed for reproducibility
        """
        logger.info(f"Creating file {filename} with size {size}")

        filepath = os.path.join(self.mount_point, filename)

        cmd = ["famfs", "creat", "-s", size]
        if randomize:
            cmd.extend(["--randomize", "--seed", str(seed)])
        cmd.append(filepath)

        self.run_command(cmd)
        logger.info(f"File {filename} created successfully")

    def create_directory(self, dirname: str):
        """
        Create a directory in FamFS (Master only).

        Args:
            dirname: Directory name
        """
        logger.info(f"Creating directory {dirname}")
        dirpath = os.path.join(self.mount_point, dirname)
        cmd = ["famfs", "mkdir", "-p", dirpath]
        self.run_command(cmd)
        logger.info(f"Directory {dirname} created successfully")

    def logplay(self):
        """
        Replay the metadata log to instantiate files (Client operation).
        This makes files created by the master visible on client nodes.
        """
        logger.info("Replaying metadata log")
        cmd = ["famfs", "logplay", self.mount_point]
        self.run_command(cmd)
        logger.info("Log replay completed")

    def flush_file(self, filename: str):
        """
        Flush processor cache for a file to ensure coherency.

        Args:
            filename: Name of the file to flush
        """
        logger.info(f"Flushing cache for {filename}")
        filepath = os.path.join(self.mount_point, filename)
        cmd = ["famfs", "flush", filepath]
        self.run_command(cmd)
        logger.info(f"Cache flushed for {filename}")

    def list_files(self) -> List[str]:
        """
        List all files in the mounted FamFS filesystem.

        Returns:
            List of file paths relative to mount point
        """
        if not self.is_mounted:
            logger.warning("Filesystem not mounted")
            return []

        files = []
        mount_path = Path(self.mount_point)

        for item in mount_path.rglob("*"):
            if item.is_file():
                files.append(str(item.relative_to(mount_path)))

        return files

    def write_data_mmap(self, filename: str, data: bytes, offset: int = 0):
        """
        Write data to a file using memory mapping.

        Args:
            filename: Name of the file
            data: Data to write
            offset: Offset in file to start writing
        """
        logger.info(f"Writing {len(data)} bytes to {filename} via mmap")

        filepath = os.path.join(self.mount_point, filename)

        try:
            with open(filepath, 'r+b') as f:
                # Get file size
                f.seek(0, 2)  # Seek to end
                file_size = f.tell()

                if offset + len(data) > file_size:
                    raise FamFSError(f"Write would exceed file size: {file_size}")

                # Memory map the file
                with mmap.mmap(f.fileno(), file_size, access=mmap.ACCESS_WRITE) as mm:
                    mm[offset:offset + len(data)] = data
                    mm.flush()  # Ensure data is written

            logger.info(f"Data written successfully to {filename}")

        except Exception as e:
            logger.error(f"Failed to write data: {e}")
            raise FamFSError(f"Write failed: {e}") from e

    def read_data_mmap(self, filename: str, size: int = -1, offset: int = 0) -> bytes:
        """
        Read data from a file using memory mapping.

        Args:
            filename: Name of the file
            size: Number of bytes to read (-1 for entire file)
            offset: Offset in file to start reading

        Returns:
            Data read from file
        """
        logger.info(f"Reading from {filename} via mmap")

        filepath = os.path.join(self.mount_point, filename)

        try:
            with open(filepath, 'rb') as f:
                # Get file size
                f.seek(0, 2)
                file_size = f.tell()

                if size == -1:
                    size = file_size - offset

                if offset + size > file_size:
                    raise FamFSError(f"Read would exceed file size: {file_size}")

                # Memory map the file
                with mmap.mmap(f.fileno(), file_size, access=mmap.ACCESS_READ) as mm:
                    data = mm[offset:offset + size]

            logger.info(f"Read {len(data)} bytes from {filename}")
            return data

        except Exception as e:
            logger.error(f"Failed to read data: {e}")
            raise FamFSError(f"Read failed: {e}") from e

    def write_structured_data(self, filename: str, data_dict: Dict):
        """
        Write structured data (JSON) to a file.

        Args:
            filename: Name of the file
            data_dict: Dictionary to serialize
        """
        json_data = json.dumps(data_dict, indent=2)
        self.write_data_mmap(filename, json_data.encode('utf-8'))

    def read_structured_data(self, filename: str) -> Dict:
        """
        Read structured data (JSON) from a file.

        Args:
            filename: Name of the file

        Returns:
            Deserialized dictionary
        """
        data = self.read_data_mmap(filename)
        # Find the end of actual JSON data (null-terminated or end of valid JSON)
        try:
            json_str = data.decode('utf-8').rstrip('\x00')
            return json.loads(json_str)
        except json.JSONDecodeError as e:
            logger.error(f"Failed to decode JSON: {e}")
            raise FamFSError(f"Invalid JSON data in {filename}") from e


class MasterNode:
    """
    Master node operations: Create filesystem, allocate files, write data.
    The master has exclusive rights to create and manage file metadata.
    """

    def __init__(self, manager: FamFSManager):
        self.manager = manager

    def setup(self, force: bool = False):
        """
        Set up the master node: create and mount filesystem.

        Args:
            force: Force creation even if filesystem exists
        """
        logger.info("=== Master Node Setup ===")

        # Create filesystem
        self.manager.create_filesystem(loglen="16m", force=force)

        # Mount filesystem
        self.manager.mount_filesystem(use_kernel=True)

        logger.info("Master node setup complete")

    def allocate_node_files(self, file_size: str = "1M"):
        """
        Allocate this node's files for writing.

        Args:
            file_size: Size of each file
        """
        logger.info(f"Allocating files for {self.manager.node_id}")

        # Create node-specific output file
        output_file = f"{self.manager.node_id}_output.dat"
        self.manager.create_file(output_file, file_size)

        # Create node-specific status file
        status_file = f"{self.manager.node_id}_status.json"
        self.manager.create_file(status_file, "4k")

        logger.info(f"Files allocated for {self.manager.node_id}")

    def write_test_data(self):
        """Write test data to this node's files."""
        logger.info(f"Writing test data from {self.manager.node_id}")

        # Write binary test data
        output_file = f"{self.manager.node_id}_output.dat"
        test_data = f"Hello from {self.manager.node_id}! ".encode('utf-8') * 100
        self.manager.write_data_mmap(output_file, test_data)

        # Write status information
        status_file = f"{self.manager.node_id}_status.json"
        status_data = {
            "node_id": self.manager.node_id,
            "timestamp": time.time(),
            "status": "active",
            "message": f"Master node {self.manager.node_id} is operational"
        }
        self.manager.write_structured_data(status_file, status_data)

        # Flush to ensure coherency
        self.manager.flush_file(output_file)
        self.manager.flush_file(status_file)

        logger.info("Test data written successfully")

    def cleanup(self):
        """Clean up master node resources."""
        logger.info("Cleaning up master node")
        self.manager.unmount_filesystem()


class ClientNode:
    """
    Client node operations: Mount filesystem, discover files, read data.
    Clients can also write to their own allocated files when needed.
    """

    def __init__(self, manager: FamFSManager, peer_nodes: List[str]):
        self.manager = manager
        self.peer_nodes = peer_nodes

    def setup(self, readonly: bool = True):
        """
        Set up the client node: mount filesystem and replay log.

        Args:
            readonly: Mount in read-only mode initially
        """
        logger.info("=== Client Node Setup ===")

        # Mount filesystem
        self.manager.mount_filesystem(use_kernel=True, readonly=readonly)

        # Replay metadata log to discover files
        self.manager.logplay()

        logger.info("Client node setup complete")

    def discover_files(self) -> List[str]:
        """
        Discover files created by other nodes.

        Returns:
            List of discovered files
        """
        logger.info("Discovering files from peers")
        files = self.manager.list_files()
        logger.info(f"Discovered {len(files)} files: {files}")
        return files

    def read_peer_data(self, peer_node_id: str):
        """
        Read data from a peer node's files.

        Args:
            peer_node_id: ID of the peer node to read from
        """
        logger.info(f"Reading data from peer: {peer_node_id}")

        try:
            # Read peer's output file
            output_file = f"{peer_node_id}_output.dat"
            data = self.manager.read_data_mmap(output_file, size=1024)
            logger.info(f"Data from {peer_node_id}: {data[:100]}")

            # Read peer's status
            status_file = f"{peer_node_id}_status.json"
            status = self.manager.read_structured_data(status_file)
            logger.info(f"Status from {peer_node_id}: {status}")

        except Exception as e:
            logger.warning(f"Could not read from {peer_node_id}: {e}")

    def write_client_data(self):
        """
        Write data to this client's own files.
        Note: Client must have write permissions for its own files.
        """
        logger.info(f"Writing data from client {self.manager.node_id}")

        try:
            output_file = f"{self.manager.node_id}_output.dat"
            client_data = f"Client {self.manager.node_id} writing! ".encode('utf-8') * 50
            self.manager.write_data_mmap(output_file, client_data)

            status_file = f"{self.manager.node_id}_status.json"
            status_data = {
                "node_id": self.manager.node_id,
                "timestamp": time.time(),
                "status": "active",
                "message": f"Client node {self.manager.node_id} updated"
            }
            self.manager.write_structured_data(status_file, status_data)

            # Flush for coherency
            self.manager.flush_file(output_file)
            self.manager.flush_file(status_file)

            logger.info("Client data written successfully")

        except Exception as e:
            logger.error(f"Failed to write client data: {e}")

    def cleanup(self):
        """Clean up client node resources."""
        logger.info("Cleaning up client node")
        self.manager.unmount_filesystem()


def master_workflow(args):
    """Execute the master node workflow."""
    logger.info("Starting MASTER node workflow")

    manager = FamFSManager(args.device, args.mount, args.node_id)
    master = MasterNode(manager)

    try:
        # Setup filesystem
        master.setup(force=args.force)

        # Allocate files for this master node
        master.allocate_node_files(file_size=args.file_size)

        # If bidirectional mode, allocate files for client nodes too
        if args.bidirectional and args.peer_nodes:
            for peer_id in args.peer_nodes:
                temp_manager = FamFSManager(args.device, args.mount, peer_id)
                temp_master = MasterNode(temp_manager)
                temp_master.allocate_node_files(file_size=args.file_size)

        # Write test data
        master.write_test_data()

        # List all files
        files = manager.list_files()
        logger.info(f"Total files in filesystem: {files}")

        if not args.no_cleanup:
            master.cleanup()
        else:
            logger.info("Leaving filesystem mounted (--no-cleanup specified)")

        logger.info("Master workflow completed successfully")

    except FamFSError as e:
        logger.error(f"Master workflow failed: {e}")
        sys.exit(1)


def client_workflow(args):
    """Execute the client node workflow."""
    logger.info("Starting CLIENT node workflow")

    manager = FamFSManager(args.device, args.mount, args.node_id)
    client = ClientNode(manager, args.peer_nodes or [])

    try:
        # Setup client
        client.setup(readonly=not args.bidirectional)

        # Wait a bit for master to complete (in real scenarios, use proper synchronization)
        if args.wait:
            logger.info(f"Waiting {args.wait} seconds for master to complete...")
            time.sleep(args.wait)

        # Discover files
        files = client.discover_files()

        # Read data from peer nodes
        for peer_id in (args.peer_nodes or []):
            client.read_peer_data(peer_id)

        # If bidirectional, write client's own data
        if args.bidirectional:
            client.write_client_data()

            # Re-read to verify
            time.sleep(1)
            client.read_peer_data(manager.node_id)

        if not args.no_cleanup:
            client.cleanup()
        else:
            logger.info("Leaving filesystem mounted (--no-cleanup specified)")

        logger.info("Client workflow completed successfully")

    except FamFSError as e:
        logger.error(f"Client workflow failed: {e}")
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        description="FamFS Shared Memory Automation Script",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Master node - create filesystem and write data
  %(prog)s --mode master --device /dev/dax0.0 --mount /mnt/famfs --node-id node1 --force

  # Client node - read data from master
  %(prog)s --mode client --device /dev/dax0.0 --mount /mnt/famfs --node-id node2 --peer-nodes node1

  # Bidirectional - both nodes can write
  %(prog)s --mode master --device /dev/dax0.0 --mount /mnt/famfs --node-id node1 --bidirectional --peer-nodes node2
  %(prog)s --mode client --device /dev/dax0.0 --mount /mnt/famfs --node-id node2 --peer-nodes node1 --bidirectional
        """
    )

    parser.add_argument(
        "--mode",
        choices=["master", "client"],
        required=True,
        help="Operation mode: master creates filesystem, client reads from it"
    )

    parser.add_argument(
        "--device",
        required=True,
        help="DAX device path (e.g., /dev/dax0.0)"
    )

    parser.add_argument(
        "--mount",
        required=True,
        help="Mount point directory (e.g., /mnt/famfs)"
    )

    parser.add_argument(
        "--node-id",
        default="node1",
        help="Unique identifier for this node (default: node1)"
    )

    parser.add_argument(
        "--peer-nodes",
        nargs="+",
        help="IDs of peer nodes to interact with"
    )

    parser.add_argument(
        "--bidirectional",
        action="store_true",
        help="Enable bidirectional mode where each node writes to its own files"
    )

    parser.add_argument(
        "--file-size",
        default="1M",
        help="Size of allocated files (default: 1M)"
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help="Force filesystem creation (master only)"
    )

    parser.add_argument(
        "--no-cleanup",
        action="store_true",
        help="Don't unmount filesystem after completion"
    )

    parser.add_argument(
        "--wait",
        type=int,
        default=2,
        help="Seconds to wait before client reads (default: 2)"
    )

    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose logging"
    )

    args = parser.parse_args()

    if args.verbose:
        logger.setLevel(logging.DEBUG)

    # Execute appropriate workflow
    if args.mode == "master":
        master_workflow(args)
    else:
        client_workflow(args)


if __name__ == "__main__":
    main()
