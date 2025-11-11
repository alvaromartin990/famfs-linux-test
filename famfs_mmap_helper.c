/*
 * FamFS Memory-Mapped I/O Helper Library
 *
 * This library provides efficient memory-mapped operations for FamFS files,
 * demonstrating direct memory access to CXL shared memory.
 *
 * Compile: gcc -shared -fPIC -o libfamfs_mmap.so famfs_mmap_helper.c
 * Usage: Can be called from C programs or via ctypes from Python
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <errno.h>
#include <stdint.h>

/* Cache line size for cache flushing */
#define CACHE_LINE_SIZE 64

/**
 * struct famfs_mmap_handle - Handle for memory-mapped file
 * @fd: File descriptor
 * @addr: Mapped memory address
 * @size: Size of mapped region
 * @writable: Whether mapping is writable
 */
typedef struct {
    int fd;
    void *addr;
    size_t size;
    int writable;
} famfs_mmap_handle_t;

/**
 * famfs_mmap_open - Open and memory-map a FamFS file
 * @filepath: Path to the file
 * @writable: 1 for read-write, 0 for read-only
 * @handle: Pointer to handle structure to populate
 *
 * Returns: 0 on success, -1 on error (check errno)
 */
int famfs_mmap_open(const char *filepath, int writable, famfs_mmap_handle_t *handle)
{
    int flags = writable ? O_RDWR : O_RDONLY;
    int prot = writable ? (PROT_READ | PROT_WRITE) : PROT_READ;
    struct stat st;

    if (!filepath || !handle) {
        errno = EINVAL;
        return -1;
    }

    /* Open the file */
    handle->fd = open(filepath, flags);
    if (handle->fd < 0) {
        perror("Failed to open file");
        return -1;
    }

    /* Get file size */
    if (fstat(handle->fd, &st) < 0) {
        perror("Failed to stat file");
        close(handle->fd);
        return -1;
    }
    handle->size = st.st_size;

    /* Memory map the file */
    handle->addr = mmap(NULL, handle->size, prot, MAP_SHARED, handle->fd, 0);
    if (handle->addr == MAP_FAILED) {
        perror("Failed to mmap file");
        close(handle->fd);
        return -1;
    }

    handle->writable = writable;

    printf("Mapped %s: %zu bytes at %p\n", filepath, handle->size, handle->addr);

    return 0;
}

/**
 * famfs_mmap_close - Unmap and close a FamFS file
 * @handle: Handle to close
 *
 * Returns: 0 on success, -1 on error
 */
int famfs_mmap_close(famfs_mmap_handle_t *handle)
{
    if (!handle || handle->fd < 0) {
        errno = EINVAL;
        return -1;
    }

    if (handle->addr && handle->addr != MAP_FAILED) {
        if (munmap(handle->addr, handle->size) < 0) {
            perror("Failed to munmap");
            return -1;
        }
    }

    close(handle->fd);
    handle->fd = -1;
    handle->addr = NULL;
    handle->size = 0;

    return 0;
}

/**
 * famfs_mmap_read - Read data from mapped memory
 * @handle: Handle to read from
 * @offset: Offset in file
 * @buffer: Buffer to read into
 * @size: Number of bytes to read
 *
 * Returns: Number of bytes read, or -1 on error
 */
ssize_t famfs_mmap_read(famfs_mmap_handle_t *handle, size_t offset,
                        void *buffer, size_t size)
{
    if (!handle || !handle->addr || !buffer) {
        errno = EINVAL;
        return -1;
    }

    if (offset + size > handle->size) {
        errno = EINVAL;
        fprintf(stderr, "Read would exceed file size\n");
        return -1;
    }

    /* Direct memory copy from mapped region */
    memcpy(buffer, (char *)handle->addr + offset, size);

    return size;
}

/**
 * famfs_mmap_write - Write data to mapped memory
 * @handle: Handle to write to
 * @offset: Offset in file
 * @data: Data to write
 * @size: Number of bytes to write
 *
 * Returns: Number of bytes written, or -1 on error
 */
ssize_t famfs_mmap_write(famfs_mmap_handle_t *handle, size_t offset,
                         const void *data, size_t size)
{
    if (!handle || !handle->addr || !data) {
        errno = EINVAL;
        return -1;
    }

    if (!handle->writable) {
        errno = EACCES;
        fprintf(stderr, "File not opened for writing\n");
        return -1;
    }

    if (offset + size > handle->size) {
        errno = EINVAL;
        fprintf(stderr, "Write would exceed file size\n");
        return -1;
    }

    /* Direct memory copy to mapped region */
    memcpy((char *)handle->addr + offset, data, size);

    /* Ensure data is written to memory (DAX bypasses page cache) */
    msync((char *)handle->addr + offset, size, MS_SYNC);

    return size;
}

/**
 * famfs_cache_flush - Flush processor cache for a region
 * @handle: Handle to flush
 * @offset: Offset in file
 * @size: Number of bytes to flush
 *
 * Returns: 0 on success, -1 on error
 *
 * Note: This uses msync() which on DAX should cause cache flushing.
 * For more explicit cache control, you might use CLWB/CLFLUSH instructions.
 */
int famfs_cache_flush(famfs_mmap_handle_t *handle, size_t offset, size_t size)
{
    if (!handle || !handle->addr) {
        errno = EINVAL;
        return -1;
    }

    if (offset + size > handle->size) {
        errno = EINVAL;
        return -1;
    }

    /* Force cache flush */
    if (msync((char *)handle->addr + offset, size, MS_SYNC) < 0) {
        perror("Failed to flush cache");
        return -1;
    }

    return 0;
}

/**
 * famfs_get_pointer - Get direct pointer to mapped memory
 * @handle: Handle
 * @offset: Offset in file
 *
 * Returns: Pointer to mapped memory at offset, or NULL on error
 *
 * Warning: Use with caution! Ensure proper synchronization for
 * concurrent access across multiple hosts.
 */
void *famfs_get_pointer(famfs_mmap_handle_t *handle, size_t offset)
{
    if (!handle || !handle->addr) {
        errno = EINVAL;
        return NULL;
    }

    if (offset >= handle->size) {
        errno = EINVAL;
        return NULL;
    }

    return (char *)handle->addr + offset;
}

/* Example usage demonstrating the API */
#ifdef FAMFS_MMAP_STANDALONE

int main(int argc, char *argv[])
{
    famfs_mmap_handle_t handle;
    char write_buf[256];
    char read_buf[256];
    int ret;

    if (argc < 2) {
        fprintf(stderr, "Usage: %s <famfs_file_path>\n", argv[0]);
        return 1;
    }

    printf("=== FamFS Memory-Mapped I/O Test ===\n\n");

    /* Open file for read-write */
    printf("Opening %s for read-write...\n", argv[1]);
    ret = famfs_mmap_open(argv[1], 1, &handle);
    if (ret < 0) {
        fprintf(stderr, "Failed to open file\n");
        return 1;
    }

    /* Write test data */
    snprintf(write_buf, sizeof(write_buf),
             "Hello from FamFS! This is test data written via mmap.");
    printf("Writing: %s\n", write_buf);

    ret = famfs_mmap_write(&handle, 0, write_buf, strlen(write_buf) + 1);
    if (ret < 0) {
        fprintf(stderr, "Failed to write data\n");
        famfs_mmap_close(&handle);
        return 1;
    }

    /* Flush cache to ensure coherency */
    printf("Flushing cache...\n");
    famfs_cache_flush(&handle, 0, strlen(write_buf) + 1);

    /* Read back the data */
    printf("Reading data back...\n");
    ret = famfs_mmap_read(&handle, 0, read_buf, sizeof(read_buf));
    if (ret < 0) {
        fprintf(stderr, "Failed to read data\n");
        famfs_mmap_close(&handle);
        return 1;
    }

    printf("Read: %s\n", read_buf);

    /* Verify */
    if (strcmp(write_buf, read_buf) == 0) {
        printf("\n✓ Success! Data matches.\n");
    } else {
        printf("\n✗ Error! Data mismatch.\n");
    }

    /* Close */
    famfs_mmap_close(&handle);

    return 0;
}

#endif /* FAMFS_MMAP_STANDALONE */
