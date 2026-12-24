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
