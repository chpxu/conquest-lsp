" CONQUEST ion input file (Conquest_ion_input), for MakeIonFiles
if exists('b:current_syntax')
  finish
endif

" The format is that of Conquest_input, but with its own tags
runtime! syntax/conquest.vim

let s:files = ['ion_tags.json']
execute 'syntax match conquestTag /^\s*\zs' . conquest#tag_pattern(['boolean'], s:files)
      \ . '/ nextgroup=conquestBoolean skipwhite contains=conquestSection'
execute 'syntax match conquestTag /^\s*\zs' . conquest#tag_pattern(['integer', 'real'], s:files)
      \ . '/ nextgroup=conquestNumber skipwhite contains=conquestSection'

let b:current_syntax = 'conquest_ion'
