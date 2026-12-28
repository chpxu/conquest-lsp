" CONQUEST coordinate file: lattice vectors, atom count, atoms
if exists('b:current_syntax')
  finish
endif

syntax case ignore

" Atom lines: x y z species MoveX MoveY MoveZ
syntax match conquestCoordsAtom /^\s*\%([^[:space:],]\+[[:space:],]\+\)\{3}\S.*$/ contains=conquestCoordsPosition
syntax match conquestCoordsPosition /^\s*\%([-+.0-9deq]\+[[:space:],]\+\)\{3}/ contained nextgroup=conquestCoordsSpecies
syntax match conquestCoordsSpecies /\d\+\ze\%([[:space:],]\|$\)/ contained nextgroup=conquestCoordsMove,conquestCoordsFixed skipwhite
syntax match conquestCoordsMove /\.\=\%(true\|t\)\.\=\ze\%([[:space:],]\|$\)/ contained nextgroup=conquestCoordsMove,conquestCoordsFixed skipwhite
syntax match conquestCoordsFixed /\.\=\%(false\|f\)\.\=\ze\%([[:space:],]\|$\)/ contained nextgroup=conquestCoordsMove,conquestCoordsFixed skipwhite
syntax match conquestCoordsLattice /\%<4l^\s*\%([-+.0-9deq]\+[[:space:],]*\)\{3}/
syntax match conquestCoordsCount /\%4l^\s*\d\+/

highlight default link conquestCoordsLattice Constant
highlight default link conquestCoordsCount Special
highlight default link conquestCoordsPosition Number
highlight default link conquestCoordsSpecies Type
highlight default link conquestCoordsMove Boolean
highlight default link conquestCoordsFixed Keyword

let b:current_syntax = 'conquest_coords'
