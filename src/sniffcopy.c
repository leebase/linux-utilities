#include <inttypes.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define IO_BUFFER_SIZE 16384U
#ifndef SNIFFCOPY_FIELD_COUNTER_MAX
#define SNIFFCOPY_FIELD_COUNTER_MAX UINTMAX_MAX
#endif

enum parse_state { FIELD_START, UNQUOTED, QUOTED, AFTER_QUOTE, AFTER_QUOTE_CR };
enum hazard_kind {
  INVALID_UTF8,
  EMBEDDED_NUL,
  FIELD_COUNT_MISMATCH,
  MALFORMED_QUOTE,
  EMBEDDED_NEWLINE,
  HAZARD_COUNT
};
struct hazard {
  bool seen;
  uintmax_t offset;
};
struct utf8_state {
  unsigned int remaining, total;
  unsigned char second_min, second_max;
  uintmax_t lead_offset;
};
struct audit {
  unsigned char delimiter;
  enum parse_state parser;
  struct utf8_state utf8;
  struct hazard hazards[HAZARD_COUNT];
  uintmax_t offset, record, fields, expected_fields;
  bool expected_set, pending_record, field_overflow, content_hazard;
};

/* argv and the standard streams are borrowed for the process lifetime. All
 * owned storage is fixed automatic parser state plus the 16 KiB I/O buffer;
 * no input byte or pointer into that buffer survives a refill. */
static void mark_hazard(struct audit *audit, enum hazard_kind kind,
                        uintmax_t offset) {
  if (!audit->hazards[kind].seen) {
    audit->hazards[kind].seen = true;
    audit->hazards[kind].offset = offset;
  }
  audit->content_hazard = true;
}

static void emit_hazard(const struct audit *audit, enum hazard_kind kind) {
  static const char *const names[HAZARD_COUNT] = {
      "INVALID_UTF8", "EMBEDDED_NUL", "FIELD_COUNT_MISMATCH",
      "MALFORMED_QUOTE", "EMBEDDED_NEWLINE"};
  const struct hazard *hazard = &audit->hazards[kind];
  if (!hazard->seen)
    return;
  if (kind == FIELD_COUNT_MISMATCH)
    (void)fprintf(
        stderr,
        "sniffcopy: FIELD_COUNT_MISMATCH: record=%" PRIuMAX " offset=%" PRIuMAX
        " expected=%" PRIuMAX " observed=%" PRIuMAX "\n",
        audit->record, hazard->offset, audit->expected_fields, audit->fields);
  else
    (void)fprintf(stderr,
                  "sniffcopy: %s: record=%" PRIuMAX " offset=%" PRIuMAX "\n",
                  names[kind], audit->record, hazard->offset);
}

static void emit_record_hazards(struct audit *audit) {
  size_t i;
  for (i = 0; i < HAZARD_COUNT; ++i) {
    emit_hazard(audit, (enum hazard_kind)i);
    audit->hazards[i] = (struct hazard){0};
  }
}

static void finish_record(struct audit *audit, uintmax_t at) {
  if (!audit->expected_set) {
    audit->expected_fields = audit->fields;
    audit->expected_set = true;
  } else if (audit->field_overflow || audit->fields != audit->expected_fields)
    mark_hazard(audit, FIELD_COUNT_MISMATCH, at);
  emit_record_hazards(audit);
  if (audit->record != UINTMAX_MAX)
    ++audit->record;
  audit->fields = 1;
  audit->field_overflow = false;
  audit->pending_record = false;
  audit->parser = FIELD_START;
}

static void add_field(struct audit *audit, uintmax_t at) {
  if (audit->fields >= (uintmax_t)SNIFFCOPY_FIELD_COUNTER_MAX) {
    audit->field_overflow = true;
    mark_hazard(audit, FIELD_COUNT_MISMATCH, at);
  } else
    ++audit->fields;
}

static void parse_byte(struct audit *audit, unsigned char byte) {
  const uintmax_t at = audit->offset;
  audit->pending_record = true;
  if (byte == '\n') {
    if (audit->parser == QUOTED) {
      mark_hazard(audit, MALFORMED_QUOTE, at);
      mark_hazard(audit, EMBEDDED_NEWLINE, at);
    }
    finish_record(audit, at);
    return;
  }
  switch (audit->parser) {
  case FIELD_START:
    if (byte == audit->delimiter)
      add_field(audit, at);
    else if (byte == '"')
      audit->parser = QUOTED;
    else
      audit->parser = UNQUOTED;
    break;
  case UNQUOTED:
    if (byte == audit->delimiter) {
      add_field(audit, at);
      audit->parser = FIELD_START;
    } else if (byte == '"')
      mark_hazard(audit, MALFORMED_QUOTE, at);
    break;
  case QUOTED:
    if (byte == '"')
      audit->parser = AFTER_QUOTE;
    break;
  case AFTER_QUOTE:
    if (byte == '"')
      audit->parser = QUOTED;
    else if (byte == audit->delimiter) {
      add_field(audit, at);
      audit->parser = FIELD_START;
    } else if (byte == '\r')
      audit->parser = AFTER_QUOTE_CR;
    else {
      mark_hazard(audit, MALFORMED_QUOTE, at);
      audit->parser = UNQUOTED;
    }
    break;
  case AFTER_QUOTE_CR:
    mark_hazard(audit, MALFORMED_QUOTE, at);
    audit->parser = UNQUOTED;
    if (byte == audit->delimiter) {
      add_field(audit, at);
      audit->parser = FIELD_START;
    } else if (byte == '"')
      mark_hazard(audit, MALFORMED_QUOTE, at);
    break;
  }
}

static void start_utf8(struct audit *audit, unsigned char byte) {
  struct utf8_state *utf8 = &audit->utf8;
  utf8->lead_offset = audit->offset;
  utf8->second_min = 0x80U;
  utf8->second_max = 0xbfU;
  if (byte >= 0xc2U && byte <= 0xdfU)
    utf8->remaining = 1;
  else if (byte >= 0xe0U && byte <= 0xefU) {
    utf8->remaining = 2;
    if (byte == 0xe0U)
      utf8->second_min = 0xa0U;
    else if (byte == 0xedU)
      utf8->second_max = 0x9fU;
  } else if (byte >= 0xf0U && byte <= 0xf4U) {
    utf8->remaining = 3;
    if (byte == 0xf0U)
      utf8->second_min = 0x90U;
    else if (byte == 0xf4U)
      utf8->second_max = 0x8fU;
  } else {
    mark_hazard(audit, INVALID_UTF8, audit->offset);
    return;
  }
  utf8->total = utf8->remaining;
}

static void validate_utf8(struct audit *audit, unsigned char byte) {
  struct utf8_state *utf8 = &audit->utf8;
  if (utf8->remaining == 0) {
    if (byte >= 0x80U)
      start_utf8(audit, byte);
    return;
  }
  if (byte < 0x80U || byte > 0xbfU ||
      (utf8->remaining == utf8->total &&
       (byte < utf8->second_min || byte > utf8->second_max))) {
    mark_hazard(audit, INVALID_UTF8, utf8->lead_offset);
    utf8->remaining = 0;
    validate_utf8(audit, byte);
  } else
    --utf8->remaining;
}

static void consume_byte(struct audit *audit, unsigned char byte) {
  validate_utf8(audit, byte);
  if (byte == 0)
    mark_hazard(audit, EMBEDDED_NUL, audit->offset);
  parse_byte(audit, byte);
  if (audit->offset != UINTMAX_MAX)
    ++audit->offset;
}

static int audit_stream(unsigned char delimiter) {
  unsigned char buffer[IO_BUFFER_SIZE];
  struct audit audit = {
      .delimiter = delimiter, .parser = FIELD_START, .record = 1, .fields = 1};
  bool output_error = false;
  bool input_error;
  for (;;) {
    const size_t count = fread(buffer, 1, sizeof(buffer), stdin);
    size_t written = 0, i;
    for (i = 0; i < count; ++i)
      consume_byte(&audit, buffer[i]);
    while (written < count) {
      const size_t amount =
          fwrite(buffer + written, 1, count - written, stdout);
      if (amount == 0 || ferror(stdout)) {
        output_error = true;
        break;
      }
      written += amount;
    }
    if (output_error || count < sizeof(buffer))
      break;
  }
  input_error = ferror(stdin) != 0;
  if (!output_error && !input_error) {
    if (audit.utf8.remaining != 0)
      mark_hazard(&audit, INVALID_UTF8, audit.utf8.lead_offset);
    if (audit.pending_record) {
      if (audit.parser == QUOTED || audit.parser == AFTER_QUOTE_CR)
        mark_hazard(&audit, MALFORMED_QUOTE, audit.offset);
      finish_record(&audit, audit.offset);
    }
  } else
    emit_record_hazards(&audit);
  if (!output_error && fflush(stdout) == EOF)
    output_error = true;
  if (output_error) {
    (void)fputs("sniffcopy: STDOUT_WRITE: output write failed\n", stderr);
    return 2;
  }
  if (input_error) {
    (void)fputs("sniffcopy: STDIN_READ: input read failed\n", stderr);
    return 2;
  }
  return audit.content_hazard ? 1 : 0;
}

static int write_information(const char *text) {
  if (fputs(text, stdout) == EOF || fflush(stdout) == EOF) {
    (void)fputs("sniffcopy: STDOUT_WRITE: output write failed\n", stderr);
    return 2;
  }
  return 0;
}

static int usage(void) {
  (void)fputs("sniffcopy: USAGE: expected --csv, --tsv, --help, or --version\n",
              stderr);
  return 2;
}

int main(int argc, char **argv) {
  const char *argument;
  if (signal(SIGPIPE, SIG_IGN) == SIG_ERR) {
    (void)fputs("sniffcopy: STDOUT_WRITE: cannot configure output\n", stderr);
    return 2;
  }
  if (argc != 2)
    return usage();
  argument = argv[1];
  if (strcmp(argument, "--help") == 0)
    return write_information("usage: sniffcopy --csv|--tsv\n");
  if (strcmp(argument, "--version") == 0)
    return write_information("sniffcopy 0.1.0\n");
  if (strcmp(argument, "--csv") == 0)
    return audit_stream(',');
  if (strcmp(argument, "--tsv") == 0)
    return audit_stream('\t');
  return usage();
}
