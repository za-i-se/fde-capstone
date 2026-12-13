-- How the text of a document was obtained. Text read by OCR is less reliable than text taken
-- from a PDF, and an image that could not be read has no text at all; whoever cites a document
-- should be able to tell.
--   direct      the source already was text (support-desk export)
--   mime        decoded from a mail file
--   pdf         extracted from a PDF, with table cells put back as "label: value"
--   ocr         read from an image by OCR
--   unreadable  an image, and no OCR was available: nothing of its content is stored
-- 文書の文章を、どうやって得たか。OCR で読んだ文章は、PDF から取り出した文章より信頼できず、
-- 読めなかった画像には文章がまったくない。文書を引用する側が、それを見分けられるようにする。
--   direct      ソースが最初から文章だった（サポート窓口のエクスポート）
--   mime        メールのファイルを復号した
--   pdf         PDF から取り出した。表のセルは「ラベル: 値」の形に戻してある
--   ocr         画像を OCR で読んだ
--   unreadable  画像で、OCR が使えなかった。中身は何も保存していない

ALTER TABLE documents ADD COLUMN extraction text NOT NULL DEFAULT 'direct'
    CHECK (extraction IN ('direct', 'mime', 'pdf', 'ocr', 'unreadable'));
UPDATE documents SET extraction = 'mime' WHERE format = 'eml';
