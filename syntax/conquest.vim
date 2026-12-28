" CONQUEST input file (Conquest_input)
if exists('b:current_syntax')
  finish
endif

syntax case ignore

syntax match conquestTag /^\s*\zs\a[[:alnum:]._-]*/ nextgroup=conquestBoolean,conquestNumber,conquestQuoted,conquestString skipwhite contains=conquestSection
execute 'syntax match conquestTag /^\s*\zs' . conquest#tag_pattern(['boolean', 'presence'])
      \ . '/ nextgroup=conquestBoolean skipwhite contains=conquestSection'
execute 'syntax match conquestTag /^\s*\zs' . conquest#tag_pattern(['integer', 'real'])
      \ . '/ nextgroup=conquestNumber skipwhite contains=conquestSection'
syntax match conquestSection /\%(^\s*\)\@<=\a[[:alnum:]_-]*\ze\./ contained

syntax match conquestString /[^[:space:]#!;][^#!;]*/ contained
syntax region conquestQuoted start=/\z(["'`]\)/ end=/\z1/ oneline contained
syntax match conquestNumber /[+-]\=\%(\d\+\.\=\d*\|\.\d\+\)\%([edq][+-]\=\d\+\)\=\ze\%([[:space:]#!;]\|$\)/ contained
syntax match conquestBoolean /\%(\.true\.\|\.false\.\|true\|false\|yes\|no\|[tfyn]\)\ze\s*\%([#!;]\|$\)/ contained

" Blocks: rows of a table, or Atom.* tags for one species
syntax region conquestBlock matchgroup=conquestBlockMark start=/^\s*%block\>/ end=/^\s*%endblock\>/ keepend fold contains=conquestBlockName,conquestTag,conquestRow,conquestBlockComment
syntax match conquestBlockName /\%(^\s*%block\s\+\)\@<=[^[:space:]#!;]\+/ contained
syntax match conquestEndName /\%(^\s*%endblock\s\+\)\@<=[^[:space:]#!;]\+/
syntax match conquestRow /^\s*[-+.0-9].*$/ contained contains=conquestRowNumber,conquestLabel,conquestBlockComment
syntax match conquestLabel /\<\a[^[:space:],#!;]*/ contained
syntax match conquestRowNumber /\%(^\|[[:space:],]\)\@<=[+-]\=\%(\d\+\.\=\d*\|\.\d\+\)\%([edq][+-]\=\d\+\)\=\ze\%([[:space:],#!;]\|$\)/ contained

syntax match conquestComment /[#!;].*$/ contains=conquestTodo,@Spell
syntax keyword conquestTodo TODO FIXME NOTE XXX contained
syntax match conquestBlockComment /[#!;].*$/ contained

syntax sync match conquestSync grouphere conquestBlock /^\s*%block\>/
syntax sync match conquestSync grouphere NONE /^\s*%endblock\>/
syntax sync minlines=50

highlight default link conquestTag Identifier
highlight default link conquestSection Type
highlight default link conquestString String
highlight default link conquestQuoted String
highlight default link conquestNumber Number
highlight default link conquestRowNumber Number
highlight default link conquestBoolean Boolean
highlight default link conquestBlockMark Keyword
highlight default link conquestBlockName Function
highlight default link conquestEndName Function
highlight default link conquestLabel String
highlight default link conquestComment Comment
highlight default link conquestBlockComment Error
highlight default link conquestTodo Todo

let b:current_syntax = 'conquest'
