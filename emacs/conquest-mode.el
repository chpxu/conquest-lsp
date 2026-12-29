;;; conquest-mode.el --- CONQUEST input files -*- lexical-binding: t; -*-

;; Package-Requires: ((emacs "29.1"))

;;; Commentary:

;; Highlighting, file detection and language server setup for CONQUEST input
;; files.  To start the server, add one of these to your init file:
;;
;;   (add-hook 'conquest-mode-hook #'eglot-ensure)
;;   (add-hook 'conquest-coords-mode-hook #'eglot-ensure)
;;
;; or #'lsp-deferred for lsp-mode.
;;
;; Conquest_ion_input uses `conquest-ion-mode', which also runs

;;; Code:

(defgroup conquest nil
  "Editing CONQUEST input files."
  :group 'languages)

(defcustom conquest-server-command '("conquest-lsp")
  "Command that starts the CONQUEST language server."
  :type '(repeat string))

;;; Conquest_input

(defvar conquest-mode-syntax-table
  (let ((table (make-syntax-table)))
    ;; #, ! and ; start comments, which end with the line
    (modify-syntax-entry ?# "<" table)
    (modify-syntax-entry ?! "<" table)
    (modify-syntax-entry ?\; "<" table)
    (modify-syntax-entry ?\n ">" table)
    ;; These belong to tag names and numbers
    (dolist (char '(?. ?_ ?- ?+ ?%))
      (modify-syntax-entry char "_" table))
    table))

(defvar conquest-font-lock-keywords
  '(("^[ \t]*\\(%\\(?:end\\)?block\\)\\_>[ \t]*\\([^ \t\n#!;]*\\)"
     (1 'font-lock-keyword-face)
     (2 'font-lock-function-name-face))
    ("^[ \t]*[[:alpha:]][[:alnum:]._-]*[ \t]+\\(\\.true\\.\\|\\.false\\.\\|true\\|false\\|yes\\|no\\|[tfyn]\\)[ \t]*\\(?:[#!;]\\|$\\)"
     1 'font-lock-constant-face)
    ("^[ \t]*\\([[:alpha:]][[:alnum:]._-]*\\)"
     1 'font-lock-variable-name-face)
    ("\\_<[-+]?\\(?:[0-9]+\\.?[0-9]*\\|\\.[0-9]+\\)\\(?:[edq][-+]?[0-9]+\\)?\\_>"
     0 'font-lock-number-face)))

;;;###autoload
(define-derived-mode conquest-mode prog-mode "CONQUEST"
  "Major mode for Conquest_input."
  (setq-local comment-start "# ")
  (setq-local comment-start-skip "[#!;]+[ \t]*")
  ;; nil: also highlight comments and strings; t: ignore case
  (setq-local font-lock-defaults '(conquest-font-lock-keywords nil t)))

;;; Conquest_ion_input, for MakeIonFiles

;; The syntax, and so the highlighting, is the same as in Conquest_input
;;;###autoload
(define-derived-mode conquest-ion-mode conquest-mode "CONQUEST-ion"
  "Major mode for Conquest_ion_input.")

(put 'conquest-ion-mode 'eglot-language-id "conquest_ion")

;;; Coordinate files

(defvar conquest-coords-font-lock-keywords
  '(("[ \t]\\([0-9]+\\)[ \t]+\\([tf]\\)[ \t]+\\([tf]\\)[ \t]+\\([tf]\\)[ \t]*$"
     (1 'font-lock-type-face)
     (2 'font-lock-constant-face)
     (3 'font-lock-constant-face)
     (4 'font-lock-constant-face))
    ("[-+]?[0-9]*\\.[0-9]+\\(?:[edq][-+]?[0-9]+\\)?" 0 'font-lock-number-face)))

;;;###autoload
(define-derived-mode conquest-coords-mode prog-mode "CONQUEST-coords"
  "Major mode for CONQUEST coordinate files."
  (setq-local font-lock-defaults '(conquest-coords-font-lock-keywords t t)))

(defun conquest--names-file-p (input file)
  "Return non-nil if the Conquest_input file INPUT names FILE as its coordinates."
  (with-temp-buffer
    (insert-file-contents input)
    (let ((case-fold-search t))
      ;; Only the first occurrence counts, as in CONQUEST
      (and (re-search-forward
            "^[ \t]*io\\.coordinates[ \t=:]+[\"']?\\([^ \t\n\"'#!;]+\\)" nil t)
           (file-equal-p (expand-file-name (match-string 1) (file-name-directory input))
                         file)))))

(defun conquest--coords-file-p ()
  "Return non-nil if a nearby Conquest_input names the current file."
  (let ((file buffer-file-name))
    (when (and file
               (not (file-remote-p file))
               (not (string-prefix-p "Conquest_input" (file-name-nondirectory file))))
      (let* ((folder (file-name-directory file))
             (parent (file-name-directory (directory-file-name folder))))
        (save-match-data
          (seq-some
           (lambda (dir)
             (and dir
                  (file-accessible-directory-p dir)
                  (seq-some (lambda (input)
                              (and (file-regular-p input)
                                   (file-readable-p input)
                                   (conquest--names-file-p input file)))
                            (directory-files dir t "\\`Conquest_input"))))
           (list folder parent)))))))

;;; File detection

;;;###autoload
(add-to-list 'auto-mode-alist '("/Conquest_input[^/]*\\'" . conquest-mode))
;;;###autoload
(add-to-list 'auto-mode-alist '("/Conquest_ion_input[^/]*\\'" . conquest-ion-mode))
;;;###autoload
(add-to-list 'auto-mode-alist
             '("/\\(?:Conquest_coord[^/]*\\|coord_next\\.dat\\|md\\.position\\)\\'"
               . conquest-coords-mode))
(add-to-list 'magic-mode-alist '(conquest--coords-file-p . conquest-coords-mode))

;;; Language server

(defvar eglot-server-programs)
(with-eval-after-load 'eglot
  (add-to-list 'eglot-server-programs
               (cons '(conquest-ion-mode conquest-mode conquest-coords-mode)
                     (lambda (&rest _) conquest-server-command))))

;; Also register with lsp-mode, if it is loaded
(defvar lsp-language-id-configuration)
(declare-function lsp-register-client "lsp-mode")
(declare-function make-lsp-client "lsp-mode")
(declare-function lsp-stdio-connection "lsp-mode")
(with-eval-after-load 'lsp-mode
  (add-to-list 'lsp-language-id-configuration '(conquest-mode . "conquest"))
  (add-to-list 'lsp-language-id-configuration '(conquest-coords-mode . "conquest_coords"))
  (add-to-list 'lsp-language-id-configuration '(conquest-ion-mode . "conquest_ion"))
  (lsp-register-client
   (make-lsp-client
    :new-connection (lsp-stdio-connection (lambda () conquest-server-command))
    :major-modes '(conquest-mode conquest-coords-mode conquest-ion-mode)
    :server-id 'conquest-lsp)))

(provide 'conquest-mode)
;;; conquest-mode.el ends here
