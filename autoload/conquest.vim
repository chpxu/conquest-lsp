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
let s:data = expand('<sfile>:p:h:h') . '/data/'
let s:tags = {}
function! conquest#tag_pattern(types) abort
  if empty(s:tags)
    for l:file in ['tags.json', 'extra_tags.json']
      for [l:name, l:tag] in items(json_decode(join(readfile(s:data . l:file), "\n")).tags)
        let l:key = tolower(l:name)
        let s:tags[l:key] = get(l:tag, 'type', get(s:tags, l:key, ''))
      endfor
    endfor
  endif
  let l:names = filter(keys(s:tags), 'index(a:types, s:tags[v:val]) >= 0')
  return '\%(' . join(map(l:names, 'escape(v:val, ".")'), '\|') . '\)\ze\%([[:space:]=:]\|$\)'
endfunction
