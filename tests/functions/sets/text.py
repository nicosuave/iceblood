# Functions of text and bytes.
from .common import *
TEMPLATES={
 't':['left({t},{i})','right({t},{i})','reverse({t})','repeat({t},{k})','lpad({t},{k},{t})','rpad({t},{k},{t})','lpad(s,{i},coalesce(nullif({t},\'\'),\'x\'))','translate({t},{t},{t})','trim({t})','ltrim({t})','rtrim({t})','trim({t},{t})','ltrim({t},{t})','rtrim({t},{t})',
  'overlay({t} placing {t} from {i})','overlay({t} placing {t} from {i} for {i})','split_part({t},{t},{i})','split_part(s,u,{i})','split_part(l,\',\',{i})','chr({i})','chr(abs(n)*100+m)','hex({t})','bin({t})','hex({b})','url_encode({t})','url_decode(s)','url_decode({t})','regexp_escape({t})',
  'left_grapheme({t},{i})','right_grapheme({t},{i})','substring_grapheme({t},{i},{i})','substring_grapheme({t},{i})','substring({t},{i},{i})','substring({t},{i})','substring({t} from {k} for {k})','substring({t} for {i})',
  'md5({t})','sha1({t})','sha256({t})','md5({b})','sha256({b})','parse_filename({t})','parse_filename({t},{o})','parse_filename({t},{o},{p})','parse_filename({t},{p})','parse_dirname({t})','parse_dirname({t},{p})','parse_dirpath({t})','parse_dirpath({t},{p})',
  'concat_ws({t},{t},{t},{i})','concat_ws({t},{t},{r})','concat_ws({t},{i},{t},null,{t})','decode({b},\'replace\')','decode({b},\'ignore\')','decode({b})','decode(encode(s))','to_base64({b})','trim(both {t} from {t})','trim(leading from {t})','trim(trailing {t} from {t})','upper({t})','lower({t})','replace({t},{t},{t})',
  'concat({t},{t},{i},{r})','concat_ws(u,{t},w,d,day,ts,ok,b)','concat({t},{b},{i})','concat(day,{i})','hex({i})','hex(w)','bin(w)','bin({i})','format_bytes({i})','format_bytes(w)','formatReadableDecimalSize(w)','to_base(abs({i}),{k}+2)','to_base(abs(n),16,{k})','to_base(m,m+2,8)','bar({r},{r},{r})','bar({r},{r},{r},{k})','bar(d,-3,3,20)'],
 'i':['length({t})','strlen({t})','bit_length({t})','octet_length({b})','ascii({t})','unicode({t})','ord({t})','strpos({t},{t})','instr(l,{t})','position({t} in {t})','levenshtein({t},{t})','levenshtein(l,{t})','damerau_levenshtein({t},{t})','hamming({t},{t})','hamming(left(s,1),right(s,1))','hamming(rpad(coalesce(s,\'\'),9,\'x\'),rpad(coalesce(t,\'\'),9,\'y\'))','length_grapheme({t})'],
 'd':['jaccard({t},{t})','jaccard(s||\'a\',t||\'b\')','jaro_similarity({t},{t})','jaro_similarity(l,{t})','jaro_winkler_similarity({t},{t})','jaro_winkler_similarity(s,l,0.6)','jaro_similarity(s,t,e)'],
 'o':['starts_with({t},{t})','{t} ^@ {t}','contains({t},{t})','ends_with({t},{t})','prefix(s,{t})','suffix(s,{t})'],
 'b':['encode({t})','from_hex({t})','from_hex(hex(s))','unbin(bin(s))','unbin({t})','from_base64({t})','from_base64(to_base64(b))','repeat({b},{k})'],
 'l':['string_split({t},{t})','str_split(l,u)','string_split(l,{t})','parse_path({t})','parse_path({t},{p})'],
}
FILLS={}
