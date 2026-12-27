"""Userinfo in output: no finding, report, baseline hash, stream or name ontolint writes holds an IRI's userinfo.

An IRI's authority may start with a *userinfo*, the part between ``scheme://`` and ``@``
(``https://alice:s3cret@example.test/x``, RFC 3986 section 3.2.1).  The part after its first ``:`` is a
password, and the part before it is a user name, or a token: GitHub, GitLab and Bitbucket accept a token
sent as the user name (``https://<token>:x-oauth-basic@github.com/...``, ``https://<token>@github.com/...``).
This module is the single place that decides where a userinfo is, for SEC014 (:func:`userinfo_password`),
SEC016 (:func:`userinfo_without_password`) and for what ontolint may write (:func:`redact_userinfo`).

**Specification.**

* *Where a userinfo is.*  The parser reads an authority by its structure, never by the characters an IRI may
  hold, because rdflib accepts IRIs with white space, ``{ } | ^ ` \\``, quotes or a line break (RDF/XML and
  JSON-LD as written, Turtle from a ``UCHAR`` escape) and a URL parser sends such a userinfo as a credential.
  An authority starts after a scheme (a letter, then letters, digits, ``+``, ``.`` or ``-``, read from the
  first letter of a run of those characters: the digits and signs that start the run are no part of it, as
  a reader takes ``1https://u:p@h`` after a list number or ``-https://u:p@h`` in a bullet; ``x1https`` is
  one scheme and a run without a letter is none) and its ``:``, then ``//``; for the schemes WHATWG calls
  special (``http``, ``https``, ``ws``, ``wss``, ``ftp``, any case) after ``:`` and its run of ``/`` and
  ``\\``, as a WHATWG parser reads ``https:/u:p@h``, ``https:\\\\u:p@h`` and ``https:u:p@h``; but a ``\\``
  after the run's last ``/`` belongs to the userinfo, as curl and ``urlsplit`` read ``https://\\a:pw@h`` (the
  user ``\\a``), so the mask covers what either reading sends.  A tab or line break may stand between the
  ``:`` and the slashes, or right after them (WHATWG removes them).  The authority runs to the first
  ``/``, ``?`` or ``#``, or the end of the text, and its userinfo up to its *last* ``@``: a URL parser
  reads ``https://u:p@ss@host`` as the password ``p@ss``.  A percent-encoded ``%40`` or ``%3A`` is data of
  the userinfo.  Not a userinfo: one that is empty or only colons (``https://@host``, ``https://:@host``),
  an ``@`` after the authority (``https://host/a@b``, ``?q=a@b``, ``#a@b``), a scheme without an
  authority (``mailto:user@host``, ``urn:x:a@b``, ``git+https:/u:p@h``).  An IRI nested in another
  (``urn:x:https://u:p@h``, ``https://h/?to=https://u:p@g``) has its own authority.
* *A reference a parser resolved as relative.*  RDF/XML (``rdf:about``, ``rdf:resource``, ``rdf:type``,
  ``xml:base``, a namespace) and the JSON-LD ``@base`` resolve a string with no scheme (``1git+https://u:p@h/x``
  or ``_x://u:p@h/x``: its run starts with a digit or a sign, or holds a ``_`` or a ``%``) against the document,
  which turns its ``//`` into ``/``: ``file:///d/1git+https:/u:p@h/x``.  The *mask* (not SEC014 and SEC016) reads
  the segment after the ``:/`` of such a run as an authority: the run must hold a letter, only letters, digits,
  ``_``, ``+``, ``.``, ``-`` and ``%``, and be no scheme (``a:/b@c``, ``file:///C:/me@x/f``, ``1:/b@c`` and
  ``=:/b@c`` stay as they are).  It cannot tell ``1git+https:/u:p@h`` from a path ``a_b:/c@d``, so the rules do
  not read it: a path that looks like it would be a credential finding.  Turtle, N-Triples, TriG, N-Quads and
  JSON-LD ``@id`` keep the ``//`` as written, and the first branch above finds them.
* *SEC014.*  A text embeds a password when one of its userinfos has a non-empty part after its first
  ``:`` (:func:`userinfo_password`); the mask hides it whatever SEC014 decides.
* *SEC016.*  A text embeds a user name only when one of its userinfos has no ``:`` or an empty part after its
  first one (:func:`userinfo_without_password`: ``https://alice@h``, ``ssh://git@h``, ``https://alice:@h``).
  Such a userinfo is a token sent as the user name or a plain user name, and the two cannot be told apart, which
  is why the mask hides both.  Every userinfo that holds data is a password (SEC014) or a user name only
  (SEC016), exactly one of the two, and the mask hides both; the one exception is the segment of a reference a
  parser resolved as relative, which only the mask reads.
* *What is masked.*  The whole userinfo, user name included, is replaced by :data:`REDACTED_USERINFO`
  (``https://****@example.test/x``).  RFC 3986 says not to render what follows the first ``:``; the user
  name is masked too because a token sent as the user name cannot be told from a name, whatever stands
  after its ``:`` (a placeholder such as ``x-oauth-basic`` or ``x-access-token``, any other string, an
  empty password, or nothing).  The cost is a user name that is not printed, which the SARIF region and
  the source still show; the alternative is a published credential.
* *Free text.*  A message or a note has no IRI delimiters, so its authority also runs to ``/ ? #``: a bare
  IRI followed, before any ``/ ? #``, by an ``@`` (``https://h has 'a'@en``) is masked up to it.  That
  over-masking is cosmetic and is the price of masking ``https://alice:pw SPACE@h`` whole.  A scheme read
  after the digits or signs that start its run is masked although no URL parser takes such a text for a
  URL (``1http:a@b`` becomes ``1http:****@b``): the same cosmetic over-masking.  A rendered
  report is masked again (:func:`redact_rendered`) with an authority that also stops at white space and
  at the delimiters of the report formats (``" < > \\``), because its fields were masked one by one
  already and a broad mask there would join a bare IRI with the next field.
* *Masking before cutting.*  A message that quotes the start of a long value masks it first (:func:`clip`):
  a userinfo cut before its ``@`` can no longer be found.
* *The result.*  ``*`` is a userinfo sub-delimiter, so a masked IRI is still an IRI with the same
  scheme, host, port, path, query and fragment.  Masking is idempotent (``****`` masks to itself) and
  leaves a text without a userinfo unchanged, character for character.  The scan is linear in the text.
* *Identity.*  Masking happens where a finding is formed (:class:`ontolint.models.Finding`, and
  ``RuleContext.add`` before it removes duplicates), before any fingerprint is computed, and the content
  hash of a blank node or a blank graph reads masked IRIs and literals: IRIs that differ only in their
  userinfo give one focus, one finding, one version 1 fingerprint, one version 2 identity and one
  blank-node identity, and no output holds a hash over a secret, which would let anyone test guesses of it
  offline.  So a baseline cannot tell one credential from another: a credential that replaces a baselined
  one at the same masked IRI is not reported again (README, "Security").
* *Channels.*  Every finding field that is rendered or hashed (focus, message, suggestion, details,
  related terms, subject and evidence), the detail of a rule's execution record, the named graphs of a
  dataset and the modules of ``--module-by namespace`` and ``--module-annotation`` (formed from masked
  text), the report written to stdout or ``--output`` and everything written to stderr while the
  command line runs (:class:`RedactingStream`), in the process and in its bounded workers.  A parser
  message about an input that holds a userinfo is withheld (:func:`withheld_parser_message`): it quotes
  a window of the source that may start or stop inside a userinfo, where no scheme says it is one.
"""

from __future__ import annotations

import codecs
import re
from collections.abc import Iterable, Iterator
from typing import Any, TextIO

REDACTED_USERINFO = "****"
"""What replaces a userinfo.  Named "redacted" so that CodeQL's sensitive-data heuristic, which takes a name with
"password", "secret", "token" or "credential" for a secret, does not take the mask for one when it reaches the
SHA-256 of a fingerprint (py/weak-sensitive-data-hashing)."""

_SCHEME_START = (
    r"(?<![A-Za-z0-9+.\-])[0-9+.\-]*"
    r"(?:(?i:https?|wss?|ftp):(?P<run>[/\\\t\n\r]*)"
    r"|[A-Za-z][A-Za-z0-9+.\-]*:[\t\n\r]*/[\t\n\r]*/)"
)
_AUTHORITY = re.compile(_SCHEME_START)
"""Where an authority starts: after a special scheme's ``:`` and its slashes, or after ``scheme://``.

The look-behind anchors a scheme at the start of its run of scheme characters, so the search never restarts
inside one: the scan is linear (CodeQL py/polynomial-redos).  The digits and signs that start the run are
skipped within that one attempt: a scheme starts with a letter, which they are not, so stepping back over
them fails at once."""

_RELATIVE = r"(?<![\w+.\-%])(?![A-Za-z][A-Za-z0-9+.\-]*:)(?=[\w+.\-%]*[^\W\d_])[\w+.\-%]+:/(?!/)"
_MASKED_AUTHORITY = re.compile(f"{_SCHEME_START}|{_RELATIVE}")
"""What the mask reads as the start of an authority: :data:`_AUTHORITY`, or the ``:/`` of an IRI that a parser
resolved as a relative path.

RDF/XML and the JSON-LD ``@base`` resolve ``1git+https://u:p@h/x`` against the document, as RFC 3986 reads a
string whose first segment has a colon but no scheme (the string starts with a digit, or holds a character no
scheme may), and the resolution turns its ``//`` into ``/``: ``file:///d/1git+https:/u:p@h/x``.  Its userinfo is the
segment after ``:/``.  The segment before it is a whole run of letters, digits, ``_``, ``+``, ``.``, ``-`` and
``%`` (so the search never restarts inside one), holds a letter, and is not a scheme (a letter, then letters,
digits, ``+``, ``.`` or ``-``): ``a:/b@c`` and ``file:///C:/me@x/f`` are paths of a valid
scheme and a drive, ``1:/b@c`` and ``=:/b@c`` hold no scheme (a run without a letter is none, as for ``123://``)
and ``x@y:/u:p@h`` (``x@y://u:p@h`` resolved) is left alone: its "scheme" ends at the last character a run holds.
The runs cannot overlap, so the scan stays linear."""

_TO_END = re.compile(r"[^/?#]*")
"""The rest of an authority: up to the first ``/``, ``?`` or ``#``."""

_TO_DELIMITER = re.compile(r"[^/?#\s\"<>\\{}|^`]*")
"""The rest of an authority in a rendered report: also up to white space and the formats' delimiters."""

_ESCAPE = re.compile(r"\\u([0-9A-Fa-f]{4})|\\U([0-9A-Fa-f]{8})|&#[xX]([0-9A-Fa-f]{1,8});|&#([0-9]{1,10});")
"""A Turtle, N-Triples or JSON ``\\u``/``\\U`` escape, or an XML character reference."""

_LINE = re.compile(r"\bline (\d+)")


def _authorities(
    text: str, rest: re.Pattern[str] = _TO_END, starts: re.Pattern[str] = _MASKED_AUTHORITY
) -> Iterator[tuple[int, int, int, int]]:
    """Each authority of ``text``, in order: where the run of scheme characters that holds its scheme starts,
    where its userinfo would start, where the authority ends and its last ``@`` before that end (``-1`` for
    none).

    Every authority is visited, also one that starts inside another (``https://public.test and https://u:p@h``,
    where the first runs to the second's ``/``).  The authorities that start inside one span of ``text`` without
    a delimiter all end where it ends, so its end and last ``@`` are found once and the scan stays linear.
    """
    end = at = -1
    for start in starts.finditer(text):
        begin = start.end()
        # A rendered report's authority stops at "\\" (an escape there), so it starts after the whole run.
        if start.group("run") is not None and rest is _TO_END:
            begin = _special_userinfo_start(text, start.start("run"), begin)
        if begin >= end:  # a span without a delimiter that no earlier authority reached
            end = rest.match(text, begin).end()  # type: ignore[union-attr]  # a starred class always matches
            at = text.rfind("@", begin, end)
        yield start.start(), begin, end, at


def _userinfos(
    text: str, rest: re.Pattern[str] = _TO_END, starts: re.Pattern[str] = _MASKED_AUTHORITY
) -> Iterator[tuple[int, int]]:
    """The ``(start, end)`` of each userinfo of ``text`` that holds data, in order; see the module specification.

    An authority that starts inside a userinfo already found ends at the same ``@``: the mask of the outer one
    covers it, so it is not yielded and the spans never overlap.
    """
    done = 0
    for _, begin, _, at in _authorities(text, rest, starts):
        if begin >= done and at > begin and text[begin:at].strip(":"):
            yield begin, at
            done = at


def _special_userinfo_start(text: str, run: int, after: int) -> int:
    """Where the userinfo of a special scheme starts, given its run of slashes ``text[run:after]``.

    It is the union of two readings.  A WHATWG parser skips every ``/`` and ``\\`` of the run, but curl and
    Python's ``urlsplit`` read the authority from just after ``//`` and take a ``\\`` there for userinfo data
    (curl sends ``\\a:pw`` as the credentials of ``https://\\a:pw@h``).  So the userinfo starts after the
    run's last ``/`` when it has one, else after the whole run (``https:\\\\u:p@h``), then after any tab or
    line break (WHATWG removes them).  The cost is bounded by the run, which the scan steps past.
    """
    slash = text.rfind("/", run, after)
    begin = after if slash < 0 else slash + 1
    while begin < after and text[begin] in "\t\n\r":
        begin += 1
    return begin


def _masked(text: str, rest: re.Pattern[str]) -> str:
    if "@" not in text:  # the fast path: almost every term and message
        return text
    pieces: list[str] = []
    done = 0
    for begin, end in _userinfos(text, rest):
        pieces += (text[done:begin], REDACTED_USERINFO)
        done = end
    return "".join(pieces) + text[done:] if pieces else text


def redact_userinfo(text: str) -> str:
    """``text`` with every IRI userinfo replaced by :data:`REDACTED_USERINFO`; see the module specification."""
    return _masked(text, _TO_END)


def redact_rendered(text: str) -> str:
    """A rendered report masked again: an authority there also ends at white space and ``" < > \\`` and the like."""
    return _masked(text, _TO_DELIMITER)


def userinfo_password(text: str) -> str | None:
    """The first password of ``text``: the non-empty part after the first ``:`` of a userinfo, else ``None``.

    This is SEC014's test, on the same userinfos the mask hides.
    """
    for begin, end in _userinfos(text, starts=_AUTHORITY):
        password = text[begin:end].partition(":")[2]
        if password:
            return password
    return None


def userinfo_without_password(text: str) -> bool:
    """Whether ``text`` holds a userinfo with data but no password: no ``:``, or nothing after the first one.

    This is SEC016's test, on the same userinfos the mask hides and the complement of :func:`userinfo_password`
    over each of them: a text with one userinfo of each kind is read by both.
    """
    return any(not text[begin:end].partition(":")[2] for begin, end in _userinfos(text, starts=_AUTHORITY))


def clip(text: str, limit: int, ellipsis: str = "") -> str:
    """``text`` masked, then cut to ``limit`` characters followed by ``ellipsis`` when it was longer.

    Every message that quotes the start of a value uses it: a userinfo cut before its ``@`` is not found by
    any mask afterwards.
    """
    masked = redact_userinfo(text)
    return masked if len(masked) <= limit else masked[:limit] + ellipsis


def has_userinfo(text: str) -> bool:
    """Whether ``text`` holds an IRI userinfo, also when it is spelled with Turtle, JSON or XML escapes."""
    return next(_userinfos(_ESCAPE.sub(_unescaped, text)), None) is not None


def _unescaped(match: re.Match[str]) -> str:
    code = int(match.group(1) or match.group(2) or match.group(3) or "0", 16) or int(match.group(4) or "0")
    return chr(code) if code <= 0x10FFFF else match.group(0)  # noqa: PLR2004 -- the last code point


def withheld_parser_message(detail: str, source: bytes) -> str:
    """``detail``, a parser's message about ``source``, or a stand-in for it when ``source`` holds a userinfo.

    rdflib's Turtle error quotes up to 60 bytes either side of the error, and its N-Triples error the rest
    of the line: a window that may begin or end inside a userinfo (``lice:s3cr``), where no scheme marks it.
    So the message of an input with a userinfo is withheld, keeping only the line number it names.
    """
    if not has_userinfo(source.decode("utf-8", errors="replace")):
        return detail
    line = _LINE.search(detail)
    where = f"at line {line.group(1)}; " if line else ""
    return f"{where}the parser's message is withheld because the input holds an IRI userinfo, which it may quote"


_AUTHORITY_END = re.compile(r"[/?#]")
"""What ends an authority (:data:`_TO_END`)."""

_SCHEME_TAIL = re.compile(r"(?<![A-Za-z0-9+.\-])[0-9+.\-]*[A-Za-z][A-Za-z0-9+.\-]*:[\t\n\r]*(?:/[\t\n\r]*)?\Z")
"""A scheme at the end of a text that a later ``//`` would give an authority (``git+https:`` then ``//u:p@h``),
read from the first letter of its run, as :data:`_AUTHORITY` reads it (``1git+https:``)."""


def _complete_lines(text: str) -> tuple[int, bool]:
    """The length of the longest prefix of ``text`` that ends with a line break outside every authority, and
    whether the last authority of ``text`` is still open (no ``/``, ``?`` or ``#`` ends it yet).

    An authority runs over line breaks to its first ``/``, ``?`` or ``#``, so a userinfo may span lines; one with
    no such end in ``text`` yet, or a scheme at its end, may still run into what is written next.  Before a line
    break outside all of them, the mask of ``text`` is the mask of each side of it: its prefix can be written.
    """
    authorities = list(_authorities(text))
    tail = _SCHEME_TAIL.search(text)
    newline = text.rfind("\n", 0, len(text) if tail is None else tail.start())
    for start, _, end, _ in reversed(authorities):
        if newline < 0 or newline > end:  # none left, or after this authority and so after all those before it
            break
        if newline > start:  # inside it: the last line break before it
            newline = text.rfind("\n", 0, start)
    return newline + 1, bool(authorities) and authorities[-1][2] == len(text)


class RedactingStream:
    """A text stream that writes through to ``stream`` with every userinfo masked (:func:`redact_userinfo`).

    The command line and its bounded workers write stderr through one, so a note, a refusal, a traceback or a
    library's warning that quotes an IRI cannot print a secret.  Text is written up to the last line break that
    no authority runs across (:func:`_complete_lines`), so what reaches ``stream`` is the mask of all the text
    written, however it was split into calls: a userinfo written in several calls, or with a line break in it,
    is masked whole.  An authority still open is held until a ``/``, ``?`` or ``#`` ends it, or until
    :meth:`drain`, which also writes a last line that has no line break.  Bytes
    written to :attr:`buffer` are decoded and masked the same way.  Everything else (``fileno``, ``encoding``
    ...) is the wrapped stream's: a write to the file descriptor itself is not masked.

    With no stream, discard writes immediately.  ``print(file=None)`` would use stdout, and opening the null
    device could take a closed standard descriptor.
    """

    def __init__(self, stream: TextIO | None) -> None:
        # A nested command must not hold text that the outer command will discard.
        if isinstance(stream, RedactingStream) and stream.stream is None:
            stream = None
        self.stream = stream
        self._pending: list[str] = []
        self._open = False  # whether the held text ends inside an authority that no "/ ? #" has ended
        self.buffer = _RedactingBuffer(self)

    def write(self, text: str) -> int:
        if self.stream is None:
            return len(text)
        self._pending.append(text)
        # The open authority runs on through a text without "/ ? #", over every line break in it: nothing is
        # written, and a run of lines held behind it costs no scan per line.
        if self._open and _AUTHORITY_END.search(text) is None:
            return len(text)
        pending = "".join(self._pending)
        cut, self._open = _complete_lines(pending)
        self._pending = [pending[cut:]]
        if cut:
            self.stream.write(redact_userinfo(pending[:cut]))
        return len(text)

    def writelines(self, lines: Iterable[str]) -> None:
        for line in lines:
            self.write(line)

    def drain(self) -> None:
        """Write the text held back, masked: a last line without its break, or one an authority is still open on."""
        pending, self._pending, self._open = "".join(self._pending), [], False
        if pending and self.stream is not None:
            self.stream.write(redact_userinfo(pending))

    def flush(self) -> None:
        """Flush the wrapped stream; text the next write could still change the mask of is held (:meth:`drain`)."""
        if self.stream is not None:
            self.stream.flush()

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 -- whatever the wrapped stream holds
        return getattr(self.stream, name)


class _RedactingBuffer:
    """The binary side of a :class:`RedactingStream`: bytes are decoded as its encoding, then written as text."""

    def __init__(self, owner: RedactingStream) -> None:
        self._owner = owner
        encoding = getattr(owner.stream, "encoding", None) or "utf-8"
        self._decoder = codecs.getincrementaldecoder(encoding)(errors="replace")

    def write(self, data: bytes) -> int:
        if self._owner.stream is not None:
            self._owner.write(self._decoder.decode(bytes(data)))
        return len(data)

    def flush(self) -> None:
        self._owner.flush()
