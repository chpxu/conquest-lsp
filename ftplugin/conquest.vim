if exists('b:did_ftplugin')
  finish
endif
let b:did_ftplugin = 1
" Comment detection
setlocal commentstring=#\ %s
setlocal comments=:#,:!,:;
" Block detection
let b:match_ignorecase = 1
let b:match_words = '^\s*%block\>:^\s*%endblock\>'
let b:undo_ftplugin = 'setlocal commentstring< comments< | unlet! b:match_ignorecase b:match_words'
