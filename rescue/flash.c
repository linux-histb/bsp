// SPDX-License-Identifier: GPL-2.0-only
/*
 * Guarded, one-shot recovery of a HiSTB system from trusted USB media.
 * The test build only accepts ordinary files. Never add a raw disk path.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <linux/lirc.h>
#include <poll.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdalign.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "layout.h"

#define MIB (1024u * 1024u)
#define LIMIT 4096
#define CHUNK MIB

/* O_DIRECT reads require sector-aligned buffers. */
static alignas(4096) unsigned char buf[CHUNK];
static alignas(4096) unsigned char proof[CHUNK];
static char task[33], pending[64], complete[64];
#ifndef FILE_TEST
static const char *usb_device;
#endif

static void fail(const char *reason)
{
	fprintf(stderr, "REFUSED: %s (errno %d)\n", reason, errno);
	exit(1);
}

static void require(bool condition, const char *reason)
{
	if (!condition)
		fail(reason);
}

static int open_regular(const char *p)
{
	struct stat st;

	require(!lstat(p, &st) && S_ISREG(st.st_mode) && st.st_nlink == 1,
		"regular file required");
	int fd = open(p, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);

	require(fd >= 0, "cannot read file");
	return fd;
}

static int exists(const char *p)
{
	struct stat st;

	if (!lstat(p, &st))
		return 1;
	require(errno == ENOENT, "directory lookup");
	return 0;
}

static void read_exact(int fd, void *buffer, size_t remaining)
{
	while (remaining) {
		ssize_t transferred = read(fd, buffer, remaining);

		if (transferred < 0 && errno == EINTR)
			continue;
		require(transferred > 0, "short read");
		remaining -= transferred;
		buffer = (char *)buffer + transferred;
	}
}

static void write_exact(int fd, const void *buffer, size_t remaining)
{
	while (remaining) {
		ssize_t transferred = write(fd, buffer, remaining);

		if (transferred < 0 && errno == EINTR)
			continue;
		require(transferred > 0, "short write");
		remaining -= transferred;
		buffer = (const char *)buffer + transferred;
	}
}

static void read_text(const char *buffer, char *out)
{
	int fd = open_regular(buffer);
	struct stat st;

	require(!fstat(fd, &st) && st.st_size > 0 && st.st_size < LIMIT,
		"bad text size");
	read_exact(fd, out, st.st_size);
	out[st.st_size] = 0;
	require(strlen(out) == (size_t)st.st_size &&
			out[st.st_size - 1] == '\n',
		"bad text format");
	close(fd);
}

/* Hash a bounded range. Read-back must also match the sealed copy. */
static void hash_fd(int fd, size_t size, char out[65], int reference_fd)
{
	int data[2], result[2], status;

	require(pipe(data) == 0 && pipe(result) == 0, "pipe");
	pid_t pid = fork();

	require(pid >= 0, "hash fork");
	if (!pid) {
		if (dup2(data[0], 0) < 0 || dup2(result[1], 1) < 0)
			_exit(125);
		close(data[0]);
		close(data[1]);
		close(result[0]);
		close(result[1]);
		execl("/bin/sha256sum", "sha256sum", (char *)NULL);
		_exit(126);
	}
	close(data[0]);
	close(result[1]);
	require(lseek(fd, 0, SEEK_SET) == 0, "hash seek");
	if (reference_fd >= 0)
		require(lseek(reference_fd, 0, SEEK_SET) == 0, "verify seek");
	while (size) {
		size_t n = size < CHUNK ? size : CHUNK;

		read_exact(fd, buf, n);
		if (reference_fd >= 0) {
			read_exact(reference_fd, proof, n);
			require(!memcmp(buf, proof, n), "byte comparison");
		}
		write_exact(data[1], buf, n);
		size -= n;
	}
	close(data[1]);
	read_exact(result[0], out, 64);
	out[64] = 0;
	close(result[0]);
	require(waitpid(pid, &status, 0) == pid && status == 0, "sha256sum");
}

/* Hash the same metadata bytes that the parser consumes. */
static void digest_text(const char *text, char out[65])
{
	int fd = memfd_create("metadata", MFD_CLOEXEC);

	require(fd >= 0, "metadata staging");
	write_exact(fd, text, strlen(text));
	hash_fd(fd, strlen(text), out, -1);
	close(fd);
}

static uint32_t be32(const unsigned char *p)
{
	return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 |
	       (uint32_t)p[2] << 8 | p[3];
}

static uint32_t crc32(const unsigned char *p, size_t n)
{
	uint32_t c = ~0u;

	while (n--) {
		c ^= *p++;
		for (int i = 0; i < 8; i++)
			c = (c >> 1) ^ ((0u - (c & 1u)) & 0xedb88320u);
	}
	return ~c;
}

static char release[32];

static bool daily_header(const unsigned char *header)
{
	unsigned char copy[64];
	uint32_t bytes = be32(header + 12);

	memcpy(copy, header, sizeof(copy));
	memset(copy + 4, 0, 4);
	return bytes && bytes <= KERNEL_BYTES - OUTER_BYTES - 64 &&
	       be32(header) == 0x27051956 && be32(header + 16) == ENTRY &&
	       be32(header + 20) == ENTRY && be32(header + 28) == 0x11020101 &&
	       be32(header + 4) == crc32(copy, sizeof(copy));
}

static bool valid_release(const char *version, size_t len)
{
	if (!len || len > 25 || !isdigit((unsigned char)*version))
		return false;
	for (size_t i = 0; i < len; i++)
		if (!isalnum((unsigned char)version[i]) &&
		    !strchr("._+-", version[i]))
			return false;
	return true;
}

static bool daily_release(const unsigned char *name)
{
	const char *version = (const char *)name + 6;
	size_t len = strnlen(version, 26);
	size_t suffix = strlen(BOARD_SUFFIX);

	if (memcmp(name, "Linux-", 6) || !valid_release(version, len) ||
	    len <= suffix || strcmp(version + len - suffix, BOARD_SUFFIX))
		return false;
	memcpy(release, version, len + 1);
	return true;
}

struct image {
	const char *name, *target;
	size_t length;
	int source_fd;
	char hash[65];
};
#ifdef FILE_TEST
#define DEVICE(part) part
#else
#define DEVICE(part) "/dev/mmcblk0" part
#endif
static struct image images[] = {
	{ .name = "kernel.img", .target = DEVICE(KERNEL_PART) },
	{ .name = "rootfs.img", .target = DEVICE(ROOT_PART) }
};

#if OUTER_BYTES
static uint32_t le32(const unsigned char *p)
{
	return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 |
	       (uint32_t)p[3] << 24;
}
#endif

/* Seal the entire image before authorization so USB changes cannot alter it. */
static void stage_image(struct image *image)
{
	int fd = open_regular(image->name);
	struct stat st;

	require(!fstat(fd, &st) && (size_t)st.st_size == image->length,
		"length mismatch");
	image->source_fd =
		memfd_create(image->name, MFD_CLOEXEC | MFD_ALLOW_SEALING);
	require(image->source_fd >= 0, "RAM staging");
	for (size_t left = image->length; left;) {
		size_t n = left < CHUNK ? left : CHUNK;

		read_exact(fd, buf, n);
		write_exact(image->source_fd, buf, n);
		left -= n;
	}
	close(fd);
	require(!fcntl(image->source_fd, F_ADD_SEALS,
		       F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_WRITE |
			       F_SEAL_SEAL),
		"seal image");
	const unsigned char *p = mmap(NULL, image->length, PROT_READ,
				      MAP_PRIVATE, image->source_fd, 0);
	require(p != MAP_FAILED, "map image");
	if (image == images) {
		const unsigned char *inner = p + OUTER_BYTES;
		uint32_t bytes = be32(inner + 12);

		require(daily_header(inner) &&
				be32(inner + 24) == crc32(inner + 64, bytes),
			"daily boot header or CRC");
#if OUTER_BYTES
		require(!memcmp(p, "ANDROID!", 8) &&
				le32(p + 8) == 64 + bytes &&
				le32(p + 12) == INNER_LOAD && !le32(p + 16) &&
				!le32(p + 24) && le32(p + 36) == OUTER_BYTES &&
				le32(p + 40) == 1 && !le32(p + 1632) &&
				le32(p + 1644) == 1648,
			"Android v1 header");
#endif
		require(daily_release(inner + 32), "daily image name");
		for (size_t i = OUTER_BYTES + 64 + bytes; i < image->length;
		     i++)
			require(!p[i], "nonzero kernel tail");
	} else {
		const unsigned char *sb = p + 1024;
		uint32_t blocks, shift, high;

		memcpy(&blocks, sb + 4, 4);
		memcpy(&shift, sb + 24, 4);
		memcpy(&high, sb + 336, 4);
		require(sb[56] == 0x53 && sb[57] == 0xef &&
				!strncmp((const char *)sb + 120, ROOT_LABEL,
					 16) &&
				!high && shift <= 2 &&
				((uint64_t)blocks << (10 + shift)) ==
					image->length,
			"ext4 label or size");
	}
	munmap((void *)p, image->length);
	hash_fd(image->source_fd, image->length, image->hash, -1);
}

static void set_led_state(const char *s)
{
	printf("%s\n", s);
	fflush(stdout);
#ifndef FILE_TEST
	int fd = open("/run/led.state", O_CREAT | O_WRONLY | O_TRUNC, 0600);

	if (fd >= 0) {
		write_exact(fd, s, strlen(s));
		close(fd);
	}
#endif
}

/* Repeats and bootloader recovery keys cannot confirm a job. */
static int accept_key(unsigned long long code, unsigned int flags,
		      unsigned long long now)
{
	static unsigned long long first, first_ms;

	static const unsigned int reserved[] = RESERVED_KEYS;

	if (flags & LIRC_SCANCODE_FLAG_REPEAT)
		return 0;
	for (size_t i = 0; i < sizeof(reserved) / sizeof(*reserved); i++)
		if (code == reserved[i])
			return 0;
	if (!first) {
		first = code;
		first_ms = now;
		return 0;
	}
	return code != first && now >= first_ms + 150;
}
#ifndef FILE_TEST
static long long monotonic_ms(void)
{
	struct timespec t;

	require(!clock_gettime(CLOCK_MONOTONIC, &t), "clock");
	return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}
#endif
static int ir_confirm(void)
{
	set_led_state("WAIT_IR");
#ifdef FILE_TEST
	FILE *stream = fopen("events", "r");

	if (!stream)
		return 0;
	unsigned long long at, scancode;
	unsigned int flags;

	while (fscanf(stream, "%llu %llx %u", &at, &scancode, &flags) == 3) {
		if (at >= 5000)
			break;
		if (accept_key(scancode, flags, at)) {
			fclose(stream);
			return 1;
		}
	}
	fclose(stream);
#else
	int fd = open("/dev/lirc0", O_RDONLY | O_NONBLOCK | O_CLOEXEC);
	unsigned int mode = LIRC_MODE_SCANCODE;

	require(fd >= 0 && !ioctl(fd, LIRC_SET_REC_MODE, &mode),
		"LIRC scancode mode");
	struct pollfd event = { .fd = fd, .events = POLLIN };
	long long start = monotonic_ms(), end = start + 5000;

	for (;;) {
		long long left = end - monotonic_ms();

		if (left <= 0)
			break;
		int ready = poll(&event, 1, (int)left);

		if (ready < 0 && errno == EINTR)
			continue;
		if (ready <= 0 || !(event.revents & POLLIN))
			break;
		struct lirc_scancode frame;

		if (read(fd, &frame, sizeof(frame)) != (ssize_t)sizeof(frame))
			break;
		long long at = (long long)(frame.timestamp / 1000000);

		if (at < start || at >= end || monotonic_ms() >= end ||
		    frame.rc_proto < RC_PROTO_NEC ||
		    frame.rc_proto > RC_PROTO_NEC32)
			continue;
		if (accept_key(frame.scancode, frame.flags, at)) {
			close(fd);
			return 1;
		}
	}
	close(fd);
#endif
	return 0;
}

#ifndef FILE_TEST
static unsigned long sysfs_number(const char *path)
{
	FILE *fp = fopen(path, "r");
	unsigned long v;

	require(fp && fscanf(fp, "%lu", &v) == 1, "sysfs geometry");
	fclose(fp);
	return v;
}

/* Verify the device tree, exact geometry and every device number. */
static void check_layout(void)
{
	DIR *dir;
	struct dirent *e;
	unsigned int found = 0;
	static const unsigned long start[] = PART_START, length[] = PART_LEN;
	static const unsigned int index[] = PART_INDEX;
	unsigned long sectors = sysfs_number("/sys/block/mmcblk0/size");
	struct stat disk;

	require(!stat("/dev/mmcblk0", &disk) && S_ISBLK(disk.st_mode),
		"internal disk");
	require(sysfs_number("/sys/block/mmcblk0/queue/logical_block_size") ==
				512 &&
			sectors >= MIN_SECTORS &&
			(!DISK_SECTORS || sectors == DISK_SECTORS),
		"sector size or disk size");
	char path[160], type[32] = { 0 };
	FILE *fp = fopen("/sys/block/mmcblk0/device/type", "r");

	require(fp && fscanf(fp, "%31s", type) == 1 && !strcmp(type, "MMC"),
		"MMC required");
	fclose(fp);
	for (int i = 0; i < PART_COUNT; i++) {
		snprintf(path, sizeof(path),
			 "/sys/block/mmcblk0/mmcblk0p%u/start", index[i]);
		require(sysfs_number(path) == start[i], "partition start");
		snprintf(path, sizeof(path),
			 "/sys/block/mmcblk0/mmcblk0p%u/size", index[i]);
		require(sysfs_number(path) ==
				(length[i] ? length[i] : sectors - start[i]),
			"partition size");
		snprintf(path, sizeof(path),
			 "/sys/block/mmcblk0/mmcblk0p%u/dev", index[i]);
		unsigned int maj, min;

		fp = fopen(path, "r");
		require(fp && fscanf(fp, "%u:%u", &maj, &min) == 2,
			"device id");
		fclose(fp);
		struct stat part;

		snprintf(path, sizeof(path), "/dev/mmcblk0p%u", index[i]);
		require(!lstat(path, &part) && S_ISBLK(part.st_mode) &&
				part.st_rdev == makedev(maj, min),
			"device node");
	}

	dir = opendir("/sys/block/mmcblk0");
	require(dir != NULL, "partition list");
	errno = 0;
	while ((e = readdir(dir))) {
		if (!strncmp(e->d_name, "mmcblk0p", 8) && isdigit(e->d_name[8]))
			found++;
	}
	require(!errno && found == PART_COUNT, "unexpected partition");
	closedir(dir);
	int fd = open("/proc/device-tree/compatible", O_RDONLY);
	char compat[sizeof(COMPAT)];

	require(fd >= 0, "board");
	read_exact(fd, compat, sizeof(compat));
	close(fd);
	require(!memcmp(compat, COMPAT, sizeof(compat)), "board identity");
}
#endif

/* Confirm both legacy encodings before applying the Ethernet address. */
static void validate_identity(int show)
{
	unsigned char sector[512];
	const unsigned char *mac = sector + IDENTITY_MAC_OFFSET;
	char header[160], serial[33] = { 0 }, address[18];
#ifdef FILE_TEST
	int fd = open_regular(DEVICE(IDENTITY_PART));
#else
	check_layout();
	int fd = open(DEVICE(IDENTITY_PART), O_RDONLY | O_NOFOLLOW);
#endif
	require(fd >= 0, "hwconfig open");
	require(lseek(fd, IDENTITY_OFFSET, SEEK_SET) == IDENTITY_OFFSET,
		"identity offset");
	read_exact(fd, sector, sizeof(sector));
	close(fd);
	require(!(mac[0] & 1) && memcmp(mac, "\0\0\0\0\0\0", 6), "unicast MAC");
	memcpy(serial, sector + IDENTITY_SERIAL_OFFSET, 32);
	require(strlen(serial) >= 4, "short serial");
	for (size_t i = 0; serial[i]; i++) {
		unsigned char symbol = serial[i];

		require(isalnum(symbol) || symbol == '_' || symbol == '-',
			"invalid serial character");
	}
	snprintf(address, sizeof(address), "%02X:%02X:%02X:%02X:%02X:%02X",
		 mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
	snprintf(header, sizeof(header),
		 IDENTITY_HEADER "\nmac=%s\nserial=%s\n", address, serial);
	require(!IDENTITY_TEXT || !memcmp(sector, header, strlen(header) + 1),
		"identity copies disagree");
	if (show)
		puts(address);
}

static void reject_conflicts(void)
{
	DIR *dir = opendir(".");

	require(dir != NULL, "USB root");
	struct dirent *e;

	errno = 0;
	while ((e = readdir(dir)))
		require(strncasecmp(e->d_name, "INPROGRESS_", 11),
			"unfinished operation");
	require(!errno, "USB directory read");
	closedir(dir);
	if (complete[0])
		require(!exists(complete), "task already completed");
}

/* A read-only remount must expose the new marker and no old trigger. */
static void persist_marker(const char *from, const char *to, const char *token)
{
	require(!exists(to), "marker collision");
#ifndef FILE_TEST
	require(!mount(usb_device, "/usb", "vfat",
		       MS_REMOUNT | MS_NOEXEC | MS_NODEV | MS_NOSUID |
			       MS_SYNCHRONOUS,
		       NULL),
		"read-only media");
#else
	require(!exists("READONLY"), "simulated read-only");
#endif
	require(renameat2(AT_FDCWD, from, AT_FDCWD, to, RENAME_NOREPLACE) == 0,
		"marker rename");
	int fd = open(".", O_RDONLY | O_DIRECTORY);

	require(fd >= 0 && !syncfs(fd), "marker sync");
	close(fd);
	sync();
#ifndef FILE_TEST
	require(!chdir("/") && !umount("/usb"), "marker unmount");
	require(!mount(usb_device, "/usb", "vfat",
		       MS_RDONLY | MS_NOEXEC | MS_NODEV | MS_NOSUID,
		       "shortname=mixed") &&
			!chdir("/usb"),
		"marker remount");
#endif
	char actual[LIMIT];

	read_text(to, actual);
	require(!exists(from) && !strcmp(actual, token), "marker read-back");
}

/* Exclusivity rejects mounted targets. Flush caches before direct reads. */
static void write_and_verify(struct image *image)
{
	struct stat st;

	require(!lstat(image->target, &st), "target node");
#ifdef FILE_TEST
	require(S_ISREG(st.st_mode) && st.st_nlink == 1 &&
			(size_t)st.st_size >= image->length,
		"test files only");
	int flags = O_NOFOLLOW | O_CLOEXEC;
#else
	require(S_ISBLK(st.st_mode), "block target required");
	int flags = O_EXCL | O_NOFOLLOW | O_CLOEXEC;
#endif
	int fd = open(image->target, O_WRONLY | flags);

	require(fd >= 0, "target busy or read-only");
	require(lseek(image->source_fd, 0, SEEK_SET) == 0, "source seek");
	for (size_t left = image->length; left;) {
		size_t n = left < CHUNK ? left : CHUNK;

		read_exact(image->source_fd, buf, n);
		write_exact(fd, buf, n);
		left -= n;
	}
	require(!fsync(fd), "fsync");
	require(!close(fd), "close target");
#ifdef FILE_TEST
	require(!exists("BAD_READBACK"), "simulated read-back error");
#else
	pid_t pid = fork();

	require(pid >= 0, "flush fork");
	if (!pid) {
		execl("/bin/blockdev", "blockdev", "--flushbufs", image->target,
		      (char *)NULL);
		_exit(127);
	}
	int status;

	require(waitpid(pid, &status, 0) == pid && !status, "blockdev flush");
	flags |= O_DIRECT;
#endif
	fd = open(image->target, O_RDONLY | flags);
	require(fd >= 0, "read-back open");
	char hash[65];

	hash_fd(fd, image->length, hash, image->source_fd);
	close(fd);
	require(!strcmp(image->hash, hash), "read-back SHA256");
	printf("verified %s %zu %s\n", image->name, image->length, hash);
}

static void open_volume(int argc, char **argv)
{
#ifdef FILE_TEST
	require(argc == 2 && !strcmp(argv[1], "--simulate"), "sandbox only");
#else
	struct stat source, mountpoint;
	char line[2048];
	FILE *cmd;

	require(argc == 2 && !strncmp(argv[1], "/dev/sd", 7),
		"expected removable USB device");
	usb_device = argv[1];
	cmd = fopen("/proc/cmdline", "r");
	require(cmd && fgets(line, sizeof(line), cmd) &&
			strstr(line, " rdinit=/init ") &&
			!strstr(line, "root=/dev/"),
		"rescue kernel required");
	fclose(cmd);
	require(!lstat(usb_device, &source) && S_ISBLK(source.st_mode) &&
			!stat("/usb", &mountpoint) &&
			source.st_rdev == mountpoint.st_dev && !chdir("/usb"),
		"USB mount mismatch");
#endif
}

/*
 * Only two paths can ever reach the writer. A canonical re-encoding
 * rejects duplicate keys, extra targets, whitespace and numeric overflow.
 */
static void parse_manifest(const char *manifest, const char *token,
			   const char *sums)
{
	char expected[LIMIT], manifest_hash[65], sums_hash[65], claimed[65];
	char targets[32], kernel_size[24], root_size[24];
	size_t kernel_bytes, root_bytes;
	const char *selection;
	int consumed = -1;
	int fields;

	fields = sscanf(
		manifest,
		"board=" BOARD "\nlayout=" LAYOUT "\npolicy=" POLICY_DIGEST
		"\ntask_id=%32[a-z0-9_-]\ntargets=%31[a-z,]\n"
		"kernel_bytes=%23[0-9]\nrootfs_bytes=%23[0-9]\n"
		"sums_sha256=%64[0-9a-f]\n%n",
		task, targets, kernel_size, root_size, claimed, &consumed);
	require(fields == 5 && consumed == (int)strlen(manifest) &&
			isalnum((unsigned char)task[0]),
		"manifest format or layout");
	snprintf(pending, sizeof(pending), "INPROGRESS_%s", task);
	snprintf(complete, sizeof(complete), "FLASHED_OK_%s", task);
	reject_conflicts();

	digest_text(manifest, manifest_hash);
	digest_text(sums, sums_hash);
	snprintf(expected, sizeof(expected), "task_id=%s\nmanifest_sha256=%s\n",
		 task, manifest_hash);
	require(!strcmp(token, expected) && !strcmp(claimed, sums_hash),
		"task token or checksum list digest");

	kernel_bytes = strtoull(kernel_size, NULL, 10);
	root_bytes = strtoull(root_size, NULL, 10);
	require(kernel_bytes || root_bytes, "no target");
	require(!kernel_bytes || kernel_bytes == KERNEL_BYTES, "kernel length");
	require(!root_bytes ||
			(root_bytes >= 4 * MIB && root_bytes <= ROOT_BYTES &&
			 root_bytes % 4096 == 0),
		"rootfs length or alignment");
	selection = kernel_bytes ? "kernel" : "rootfs";
	if (kernel_bytes && root_bytes)
		selection = "kernel,rootfs";
	snprintf(expected, sizeof(expected),
		 "board=" BOARD "\nlayout=" LAYOUT "\npolicy=" POLICY_DIGEST
		 "\ntask_id=%s\ntargets=%s\nkernel_bytes=%zu\n"
		 "rootfs_bytes=%zu\nsums_sha256=%s\n",
		 task, selection, kernel_bytes, root_bytes, sums_hash);
	require(!strcmp(manifest, expected), "noncanonical manifest");
	images[0].length = kernel_bytes;
	images[1].length = root_bytes;
}

#ifndef FILE_TEST
static void check_free_memory(void)
{
	FILE *mem = fopen("/proc/meminfo", "r");
	char line[160];
	unsigned long free_kib = 0;
	size_t staging_kib = (images[0].length + images[1].length) / 1024;

	require(mem != NULL, "RAM status");
	while (fgets(line, sizeof(line), mem)) {
		if (sscanf(line, "MemAvailable: %lu", &free_kib) == 1)
			break;
	}
	fclose(mem);
	require(free_kib > staging_kib + 128 * 1024,
		"insufficient staging RAM");
}
#endif

/* Walk each component without following symlinks outside the target. */
static bool module_index(const char *root)
{
	static const char *const dirs[] = { "usr", "lib", "modules", release };
	struct stat st;
	bool ok;
	int fd = open(root, O_DIRECTORY | O_NOFOLLOW | O_RDONLY);

	if (fd < 0)
		return false;
	for (size_t i = 0; i < sizeof(dirs) / sizeof(*dirs); i++) {
		int next = openat(fd, dirs[i],
				  O_DIRECTORY | O_NOFOLLOW | O_RDONLY);

		close(fd);
		if (next < 0)
			return false;
		fd = next;
	}
	ok = !fstatat(fd, "modules.dep", &st, AT_SYMLINK_NOFOLLOW) &&
	     S_ISREG(st.st_mode) && st.st_size > 0;
	close(fd);
	return ok;
}

static void check_installed_modules(void)
{
#ifdef FILE_TEST
	bool ok = module_index(ROOT_PART "-root");
#else
	const char *root = "/run/check-root";
	unsigned long flags = MS_RDONLY | MS_NODEV | MS_NOSUID | MS_NOEXEC;
	bool ok;

	require(!mkdir(root, 0700), "root mount point");
	/* A plain read-only ext4 mount could replay the journal. */
	require(!mount(DEVICE(ROOT_PART), root, "ext4", flags, "noload"),
		"root read-only mount");
	ok = module_index(root);
	require(!umount(root) && !rmdir(root), "root unmount");
#endif
	require(ok, "missing " ROOT_PART " modules for selected kernel");
}

static void check_retained_kernel(char *job)
{
	static const char prefix[] = "ROOTFS_KRELS=";
	static const char retry[] =
		"retained kernel missing or incompatible, stage paired --kernel + --rootfs";
	unsigned char header[64];
	char *list, *item;
	bool match = false;
	int fd;

#ifdef FILE_TEST
	struct stat st;

	require(!lstat(DEVICE(KERNEL_PART), &st) && S_ISREG(st.st_mode), retry);
#endif
	fd = open(DEVICE(KERNEL_PART), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
	require(fd >= 0 && pread(fd, header, sizeof(header), OUTER_BYTES) ==
				   sizeof(header),
		retry);
	close(fd);
	require(daily_header(header) && daily_release(header + 32), retry);
	require(!strncmp(job, prefix, sizeof(prefix) - 1),
		"rootfs module list");
	job[strlen(job) - 1] = 0;
	list = job + sizeof(prefix) - 1;
	while ((item = strsep(&list, ","))) {
		require(valid_release(item, strlen(item)),
			"rootfs module release");
		if (!strcmp(item, release))
			match = true;
	}
	require(match, retry);
}

static void check_payloads(const char *sums)
{
	char expected[LIMIT] = { 0 }, job[LIMIT];

	set_led_state("CHECK");
#ifndef FILE_TEST
	check_free_memory();
#endif
	for (size_t i = 0; i < 2; i++) {
		size_t offset = strlen(expected);

		if (!images[i].length)
			continue;
		stage_image(&images[i]);
		snprintf(expected + offset, sizeof(expected) - offset,
			 "%s  %s\n", images[i].hash, images[i].name);
	}
	if (!images[0].length) {
		size_t offset = strlen(expected);
		char hash[65];

		read_text("job.env", job);
		digest_text(job, hash);
		snprintf(expected + offset, sizeof(expected) - offset,
			 "%s  job.env\n", hash);
	}
	require(!strcmp(sums, expected), "invalid payload SHA256");
	if (!images[0].length)
		check_retained_kernel(job);
	else if (!images[1].length)
		check_installed_modules();
}

/*
 * An interrupted job must stay visible and block automatic re-entry.
 * Persist the intent before touching eMMC. Publish success only after
 * reading back every byte, with the kernel committed last.
 */
static void run_job(const char *trigger, const char *token)
{
	char current[LIMIT];

	reject_conflicts();
	require(!exists(!strcmp(trigger, "FORCE_FLASH") ? "FLASH_PLAN"
							: "FORCE_FLASH"),
		"conflicting trigger");
	read_text(trigger, current);
	require(!strcmp(token, current), "trigger changed");
	persist_marker(trigger, pending, token);
#ifdef FILE_TEST
	require(!exists("POWER_CUT"), "power cut after marker");
#else
	check_layout();
#endif
	set_led_state("WRITE");
	for (int i = 1; i >= 0; i--) {
		if (images[i].length)
			write_and_verify(&images[i]);
	}
	persist_marker(pending, complete, token);
	set_led_state("DONE");
}

int main(int argc, char **argv)
{
	char manifest[LIMIT], token[LIMIT], sums[LIMIT];
	bool force, interactive;
	const char *trigger;

	if (argc == 2 && !strcmp(argv[1], "--mac")) {
		validate_identity(1);
		return 0;
	}

	/* Unapproved boards can validate identity but cannot write. */
	require(FLASH_ENABLED, "flashing disabled for this board");
	open_volume(argc, argv);
	reject_conflicts();
	force = exists("FORCE_FLASH");
	interactive = exists("FLASH_PLAN");
	if (!force && !interactive) {
		set_led_state("IDLE");
		return 0;
	}

	require(force != interactive, "ambiguous triggers");
	validate_identity(0);
	trigger = force ? "FORCE_FLASH" : "FLASH_PLAN";
	read_text("FLASH_MANIFEST", manifest);
	read_text(trigger, token);
	read_text("SHA256SUMS", sums);
	parse_manifest(manifest, token, sums);
	check_payloads(sums);
	if (interactive && !ir_confirm()) {
		set_led_state("IDLE");
		return 0;
	}
	run_job(trigger, token);
	return 0;
}
