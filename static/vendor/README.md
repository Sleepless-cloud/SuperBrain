# Local UI assets

Pinned copies of the versions already referenced by the application:

- Bootstrap 4.6.0, from jsDelivr; original LICENSE included.
- jQuery 3.6.0, from jsDelivr; original LICENSE.txt included.
- Font Awesome Free 5.15.4, from cdnjs; original LICENSE.txt included.
- KaTeX 0.16.11, from jsDelivr; original LICENSE included.

Font-face declarations retain WOFF2 sources for modern browsers. Legacy font sources and source-map
references are removed so Django's static manifest resolves every referenced local file.
The existing Marked bundle remains in `static/js/vendor/marked.min.js`.

These files are served locally; loading the application does not require the public asset CDNs or Google Fonts.
