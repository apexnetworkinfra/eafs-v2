import 'dart:typed_data';

import 'save_file_stub.dart'
    if (dart.library.js_interop) 'save_file_web.dart'
    if (dart.library.io) 'save_file_io.dart' as impl;

/// Web: downloads the file in the browser. Phone/PC: saves it and opens it with the default app.
Future<void> saveAndOpen(Uint8List bytes, String fileName, {String mime = 'application/pdf'}) =>
    impl.saveAndOpen(bytes, fileName, mime);
