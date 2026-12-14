#include <errno.h>
#include <signal.h>
#include <stddef.h>
#include <string.h>
#include <unistd.h>

/*
 * termquote is a fixed-memory stdin-to-stdout filter.  Every input byte is
 * either preserved as LF, copied when it is safe printable ASCII, or written
 * as the four-byte upper-case form \xHH.  Fourfold expansion is therefore the
 * worst case, and the compile-time assertion below proves the output buffer
 * always bounds one whole input buffer.
 */

#define TERMQUOTE_INPUT_SIZE 16384U
#define TERMQUOTE_OUTPUT_SIZE 65536U

#define TERMQUOTE_USAGE "termquote: USAGE\n"
#define TERMQUOTE_READ_ERROR "termquote: STDIN_READ\n"
#define TERMQUOTE_WRITE_ERROR "termquote: STDOUT_WRITE\n"
#define TERMQUOTE_SIGNAL_ERROR "termquote: SIGNAL_SETUP\n"
#define TERMQUOTE_HELP "usage: termquote [--help|--version]\n"
#define TERMQUOTE_VERSION "termquote 0.1.0\n"

_Static_assert(TERMQUOTE_OUTPUT_SIZE >= 4U * TERMQUOTE_INPUT_SIZE,
               "output buffer must bound fourfold byte expansion");

/* Write every byte, retrying interrupted calls and rejecting zero progress. */
static int write_all(int fd, const unsigned char *data, size_t length) {
  size_t offset = 0;
  while (offset < length) {
    const ssize_t count = write(fd, data + offset, length - offset);
    if (count < 0) {
      if (errno == EINTR)
        continue;
      return -1;
    }
    if (count == 0)
      return -1;
    offset += (size_t)count;
  }
  return 0;
}

/* Diagnostics are fixed ASCII and best-effort if stderr itself is broken. */
static void write_diagnostic(const char *text, size_t length) {
  (void)write_all(STDERR_FILENO, (const unsigned char *)text, length);
}

static ssize_t read_input(unsigned char *buffer, size_t capacity) {
  for (;;) {
    const ssize_t count = read(STDIN_FILENO, buffer, capacity);
    if (count < 0 && errno == EINTR)
      continue;
    return count;
  }
}

/* Map one input buffer into the output buffer; returns the produced length. */
static size_t quote_bytes(const unsigned char *input, size_t length,
                          unsigned char *output) {
  static const char hex[] = "0123456789ABCDEF";
  size_t produced = 0;
  size_t i;
  for (i = 0; i < length; i++) {
    const unsigned char byte = input[i];
    if (byte == '\n' || (byte >= 0x20U && byte <= 0x7eU && byte != '\\')) {
      output[produced++] = byte;
    } else {
      output[produced++] = '\\';
      output[produced++] = 'x';
      output[produced++] = (unsigned char)hex[(byte >> 4) & 0x0fU];
      output[produced++] = (unsigned char)hex[byte & 0x0fU];
    }
  }
  return produced;
}

static int run_filter(void) {
  unsigned char input[TERMQUOTE_INPUT_SIZE];
  unsigned char output[TERMQUOTE_OUTPUT_SIZE];

  for (;;) {
    const ssize_t count = read_input(input, sizeof(input));
    size_t produced;
    if (count < 0) {
      write_diagnostic(TERMQUOTE_READ_ERROR, sizeof(TERMQUOTE_READ_ERROR) - 1U);
      return 2;
    }
    if (count == 0)
      return 0;
    produced = quote_bytes(input, (size_t)count, output);
    if (write_all(STDOUT_FILENO, output, produced) != 0) {
      write_diagnostic(TERMQUOTE_WRITE_ERROR,
                       sizeof(TERMQUOTE_WRITE_ERROR) - 1U);
      return 2;
    }
  }
}

int main(int argc, char **argv) {
  struct sigaction ignore_pipe;
  /* Classify argv first, but protect stderr before emitting usage. See
   * test_usage_with_closed_stderr_pipe_retains_status_2. */
  const int usage_error =
      argc > 2 || (argc == 2 && strcmp(argv[1], "--help") != 0 &&
                   strcmp(argv[1], "--version") != 0);

  /* A closed downstream pipe must surface as STDOUT_WRITE status 2. */
  memset(&ignore_pipe, 0, sizeof(ignore_pipe));
  ignore_pipe.sa_handler = SIG_IGN;
  const int signal_error = sigemptyset(&ignore_pipe.sa_mask) != 0 ||
                           sigaction(SIGPIPE, &ignore_pipe, NULL) != 0;
  if (usage_error) {
    write_diagnostic(TERMQUOTE_USAGE, sizeof(TERMQUOTE_USAGE) - 1U);
    return 2;
  }
  if (signal_error) {
    write_diagnostic(TERMQUOTE_SIGNAL_ERROR,
                     sizeof(TERMQUOTE_SIGNAL_ERROR) - 1U);
    return 2;
  }

  if (argc == 2) {
    if (strcmp(argv[1], "--help") == 0) {
      if (write_all(STDOUT_FILENO, (const unsigned char *)TERMQUOTE_HELP,
                    sizeof(TERMQUOTE_HELP) - 1U) != 0) {
        write_diagnostic(TERMQUOTE_WRITE_ERROR,
                         sizeof(TERMQUOTE_WRITE_ERROR) - 1U);
        return 2;
      }
      return 0;
    }
    if (strcmp(argv[1], "--version") == 0) {
      if (write_all(STDOUT_FILENO, (const unsigned char *)TERMQUOTE_VERSION,
                    sizeof(TERMQUOTE_VERSION) - 1U) != 0) {
        write_diagnostic(TERMQUOTE_WRITE_ERROR,
                         sizeof(TERMQUOTE_WRITE_ERROR) - 1U);
        return 2;
      }
      return 0;
    }
  }
  return run_filter();
}
