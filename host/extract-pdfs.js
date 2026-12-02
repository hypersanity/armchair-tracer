ObjC.import('Foundation');
ObjC.import('PDFKit');
// Authored read-only PDF text extraction through macOS frameworks.
// `--limit=N` first: the text written for one PDF stays within N bytes (UTF-8). A PDF whose text would
// pass N is not written; its row says "stopped": true, so the host never charges or reads more than it allowed.
// each page is sized from its character count (PDFPage numberOfCharacters: the length of the page's
// string, linefeeds and inserted spaces included) BEFORE its text is built. Every character is at least one UTF-8
// byte, so a page whose heading and count alone would pass what is left is never built: the row says "textBuilt":
// false and names the page and its count. A page within the count is built (at most that many characters) and
// measured in bytes; if those bytes pass the limit it stops there ("textBuilt": true). A page with no characters is
// "[No text layer]" without asking for its text. A count that is not a whole number fails the helper. Written rows add
// "counted" (the pages' character counts) and "built" (the characters of the text built for them).
function utf8Bytes(s) {
  var n = 0;
  for (var i = 0; i < s.length; i++) {
    var c = s.charCodeAt(i);
    n += c < 0x80 ? 1 : c < 0x800 ? 2 : (c >= 0xD800 && c < 0xDC00) ? 4 : (c >= 0xDC00 && c < 0xE000) ? 0 : 3;
  }
  return n;
}
function run(args) {
  var rows = [];
  var limit = Infinity;
  if (args.length && /^--limit=[0-9]+$/.test(args[0])) { limit = Number(args[0].slice(8)); args = args.slice(1); }
  args.forEach(function(file) {
    var doc = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(file));
    if (!doc) throw new Error('Cannot open PDF: ' + file);
    var text = '', bytes = 0, stopped = null, counted = 0, built = 0;
    var count = Number(doc.pageCount);
    for (var i = 0; i < count; i++) {
      var page = doc.pageAtIndex(i);
      var head = '\n\n## PDF page ' + (i + 1) + '\n\n';
      var chars = Number(page.numberOfCharacters);
      if (!(chars >= 0 && chars % 1 === 0)) throw new Error('Cannot count the characters of page ' + (i + 1) + ': ' + file);
      if (bytes + utf8Bytes(head) + chars > limit) {            // over the limit before its text is built
        stopped = {page: i + 1, pageCharacters: chars, textBuilt: false}; break;
      }
      var str = chars > 0 ? page.string : null;
      var body = str ? ObjC.unwrap(str) : '';
      var piece = head + (body ? body : '[No text layer]');
      var n = utf8Bytes(piece);
      if (bytes + n > limit) { stopped = {page: i + 1, pageCharacters: chars, textBuilt: true}; break; }
      text += piece; bytes += n; counted += chars; built += body.length;
    }
    var out = file.replace(/\.pdf$/, '.full.txt');
    if (stopped) {
      rows.push({pdf:file, pages:count, stopped:true, limit:limit, page:stopped.page,
        pageCharacters:stopped.pageCharacters, textBuilt:stopped.textBuilt});
      return;
    }
    var ok = $.NSString.stringWithString(text).writeToFileAtomicallyEncodingError(out, true, $.NSUTF8StringEncoding, null);
    if (!ok) throw new Error('Cannot write extraction: ' + out);
    rows.push({pdf:file, pages:count, textCharacters:text.length, textBytes:bytes, counted:counted, built:built,
      output:out});
  });
  return JSON.stringify(rows);
}
