function! conquest#is_coords(path) abort
  if &buftype !=# '' || a:path =~# '^\a\+://' || fnamemodify(a:path, ':t') =~# '^Conquest_input'
    return 0
  endif
  let l:folder = fnamemodify(a:path, ':h')
  for l:dir in [l:folder, fnamemodify(l:folder, ':h')]
    for l:input in glob(fnameescape(l:dir) . '/Conquest_input*', 1, 1)
      if !filereadable(l:input)
        continue
      endif
      for l:line in readfile(l:input)
        let l:name = matchstr(l:line, '\c^\s*io\.coordinates[ \t=:]\+["'']\?\zs[^ \t"''#!;]\+')
        if l:name !=# ''
          let l:target = l:name =~# '^/' ? l:name : l:dir . '/' . l:name
          if resolve(simplify(l:target)) ==# resolve(simplify(a:path))
            return 1
          endif
          break 

        endif
      endfor
    endfor
  endfor
  return 0
endfunction

" Pattern matching every tag of the given types of the LSP.
" The optional argument lists the files in data/ to read the tags from.
let s:data = expand('<sfile>:p:h:h') . '/data/'
let s:tags = {}
function! conquest#tag_pattern(types, ...) abort
  let l:files = a:0 ? a:1 : ['tags.json', 'extra_tags.json']
  let l:set = join(l:files)
  if !has_key(s:tags, l:set)
    let l:tags = {}
    for l:file in l:files
      for [l:name, l:tag] in items(json_decode(join(readfile(s:data . l:file), "\n")).tags)
        let l:key = tolower(l:name)
        let l:tags[l:key] = get(l:tag, 'type', get(l:tags, l:key, ''))
      endfor
    endfor
    let s:tags[l:set] = l:tags
  endif
  let l:names = filter(keys(s:tags[l:set]), 'index(a:types, s:tags[l:set][v:val]) >= 0')
  return '\%(' . join(map(l:names, 'escape(v:val, ".")'), '\|') . '\)\ze\%([[:space:]=:]\|$\)'
endfunction
