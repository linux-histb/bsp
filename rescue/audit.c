// SPDX-License-Identifier: GPL-2.0-only
/* Read-only rescue benchmarks and a legacy 20,000-bit health screen. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "layout.h"

#define MIB (1024U * 1024)
#define WINDOW 20000
#define RANDOM_READS 4096

static unsigned char *buffer;

static void fail(const char *reason)
{
	perror(reason);
	exit(EXIT_FAILURE);
}

static double seconds(void)
{
	struct timespec ts;

	if (clock_gettime(CLOCK_MONOTONIC, &ts))
		fail("clock_gettime");
	return ts.tv_sec + ts.tv_nsec / 1000000000.0;
}

static int open_disk(const char *name)
{
	struct stat st;
	int fd = open(name, O_RDONLY | O_DIRECT | O_CLOEXEC | O_NOFOLLOW);

	if (fd < 0 || fstat(fd, &st))
		fail(name);
#ifndef AUDIT_FILE_TEST
	if (!S_ISBLK(st.st_mode)) {
		fprintf(stderr, "%s must be a block device\n", name);
		exit(EXIT_FAILURE);
	}
#endif
	return fd;
}

static void direct_read(int fd, size_t size, off_t offset)
{
	ssize_t n = pread(fd, buffer, size, offset);

	if (n < 0)
		fail("pread");
	if ((size_t)n != size) {
		fprintf(stderr, "short read at %lld\n", (long long)offset);
		exit(EXIT_FAILURE);
	}
}

static void benchmark(void)
{
	int fd = open_disk("/dev/mmcblk0");
	unsigned int seed = 311;
	double start = seconds();
	unsigned int i;
	double elapsed;

	for (i = 0; i < 512; i++)
		direct_read(fd, MIB, (off_t)i * MIB);
	printf("Sequential 512 x 1 MiB: %.2f MiB/s\n",
	       512 / (seconds() - start));
	start = seconds();
	for (i = 0; i < RANDOM_READS; i++) {
		off_t page = rand_r(&seed) % (512 * MIB / 4096);

		direct_read(fd, 4096, page * 4096);
	}
	elapsed = seconds() - start;
	printf("Random %u x 4096 B: %.2f MiB/s, %.0f IOPS\n", RANDOM_READS,
	       RANDOM_READS / 256.0 / elapsed, RANDOM_READS / elapsed);
	close(fd);
}

/* Both the direct reader and the digest process must finish successfully. */
static int digest(const char *name, size_t bytes)
{
	int fd = open_disk(name);
	int pipefd[2], status;
	unsigned int i;
	pid_t child;

	if (pipe(pipefd))
		fail("pipe");
	child = fork();
	if (child < 0)
		fail("fork");
	if (!child) {
		close(pipefd[1]);
		if (dup2(pipefd[0], STDIN_FILENO) < 0)
			fail("dup2");
		close(pipefd[0]);
		execlp("sha256sum", "sha256sum", (char *)NULL);
		fail("sha256sum");
	}
	close(pipefd[0]);
	for (i = 0; bytes; i++) {
		size_t pos = 0;
		size_t amount = bytes < MIB ? bytes : MIB;

		bytes -= amount;

		direct_read(fd, amount, (off_t)i * MIB);
		while (pos < amount) {
			ssize_t n =
				write(pipefd[1], buffer + pos, amount - pos);

			if (n <= 0)
				fail("SHA-256 pipe");
			pos += n;
		}
	}
	close(pipefd[1]);
	close(fd);
	if (waitpid(child, &status, 0) < 0)
		fail("waitpid");
	return !WIFEXITED(status) || WEXITSTATUS(status);
}

static int screen(void)
{
	static const int low[] = { 2315, 1114, 527, 240, 103, 103 };
	static const int high[] = { 2685, 1386, 723, 384, 209, 209 };
	int counts[2][6] = { 0 }, bins[16] = { 0 };
	int prev = 0, length = 0, longest = 0, ones = 0;
	int repeats = 0, runs_ok = 1, squares = 0;
	unsigned int i, j;
	double poker;

	for (i = 0; i <= WINDOW; i++) {
		int bit = (buffer[i / 8] >> (7 - (i % 8))) & 1;

		if (length && (bit != prev || i == WINDOW)) {
			counts[prev][length >= 6 ? 5 : length - 1]++;
			if (length > longest)
				longest = length;
			length = 0;
		}
		if (i == WINDOW)
			break;
		ones += bit;
		prev = bit;
		length++;
	}
	for (i = 0; i < WINDOW / 8; i++) {
		bins[buffer[i] >> 4]++;
		bins[buffer[i] & 15]++;
	}
	for (i = 0; i < 16; i++)
		squares += bins[i] * bins[i];
	poker = 16.0 * squares / 5000 - 5000;
	for (i = 0; i < 2; i++) {
		printf("runs[%u] (1..5,6+) =", i);
		for (j = 0; j < 6; j++) {
			int n = counts[i][j];

			printf(" %d", n);
			if (n < low[j] || n > high[j])
				runs_ok = 0;
		}
		putchar('\n');
	}
	for (i = 4; i < MIB; i += 4)
		if (!memcmp(buffer + i - 4, buffer + i, 4))
			repeats++;
	printf("monobit=%d poker=%.4f runs_ok=%d longest=%d repeated_u32=%d\n",
	       ones, poker, runs_ok, longest, repeats);
	return ones <= 9725 || ones >= 10275 || poker <= 2.16 ||
	       poker >= 46.17 || !runs_ok || longest >= 26 || repeats;
}

static int entropy(int fd)
{
	double start = seconds();
	size_t pos = 0;

	while (pos < MIB) {
		ssize_t n = read(fd, buffer + pos, MIB - pos);

		if (n < 0)
			fail("hwrng read");
		if (!n) {
			fputs("short input\n", stderr);
			return EXIT_FAILURE;
		}
		pos += n;
	}
	printf("1048576 bytes: %.2f KiB/s\n", 1024 / (seconds() - start));
	close(fd);
	return screen();
}

int main(int argc, char **argv)
{
	alarm(600);
	buffer = aligned_alloc(65536, MIB);
	if (!buffer)
		fail("aligned_alloc");
	if (argc != 2)
		return 2;
	if (!strcmp(argv[1], "bench")) {
		benchmark();
		return 0;
	}
	if (!strcmp(argv[1], "kernel"))
		return digest("/dev/mmcblk0" KERNEL_PART, KERNEL_BYTES);
	if (!strcmp(argv[1], "root"))
		return digest("/dev/mmcblk0" ROOT_PART,
			      ROOT_BYTES < 256 * MIB ? ROOT_BYTES : 256 * MIB);
	if (!strcmp(argv[1], "trng"))
		return entropy(open("/dev/hwrng", O_RDONLY | O_NOFOLLOW));
	if (!strcmp(argv[1], "vector"))
		return entropy(STDIN_FILENO);
	return 2;
}
