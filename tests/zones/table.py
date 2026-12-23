"""Writes pkg/zone/table.blood from a `tzdata.zi`, which the package tzdata on PyPI has in tzdata/zoneinfo.

usage: table.py tzdata.zi > pkg/zone/table.blood"""
import sys

text = open(sys.argv[1]).read().split('\n')
version = text[0].split()[-1]
lines = [l for l in text if l and not l.startswith('#')]
# The names of ICU that aren't in the database: old ones of three letters, and those of System V, whose rules it once had.
links = '''ACT Australia/Darwin,AET Australia/Sydney,AGT America/Argentina/Buenos_Aires,ART Africa/Cairo,AST America/Anchorage,BET America/Sao_Paulo,
BST Asia/Dhaka,CAT Africa/Maputo,CNT America/St_Johns,CST America/Chicago,CTT Asia/Shanghai,EAT Africa/Nairobi,ECT Europe/Paris,IET America/Indiana/Indianapolis,
IST Asia/Kolkata,JST Asia/Tokyo,MIT Pacific/Apia,NET Asia/Yerevan,NST Pacific/Auckland,PLT Asia/Karachi,PNT America/Phoenix,PRT America/Puerto_Rico,
PST America/Los_Angeles,SST Pacific/Guadalcanal,VST Asia/Ho_Chi_Minh,Canada/East-Saskatchewan America/Regina,US/Pacific-New America/Los_Angeles,
SystemV/AST4 Etc/GMT+4,SystemV/EST5 Etc/GMT+5,SystemV/CST6 Etc/GMT+6,SystemV/MST7 Etc/GMT+7,SystemV/PST8 Etc/GMT+8,SystemV/YST9 Etc/GMT+9,SystemV/HST10 Etc/GMT+10'''
to = dict(l.split()[2:0:-1] for l in lines if l.startswith('L '))
for l in links.replace('\n', '').split(','):
    name, zone = l.split()
    lines.append(f'L {to.get(zone, zone)} {name}')
lines += [f'R SystemV {r}' for r in ('1850 1973 - Ap lastSu 2 1 D', '1850 1973 - O lastSu 2 0 S', '1974 o - Ja 6 2 1 D', '1974 o - N lastSu 2 0 S', '1975 o - F 23 2 1 D', '1975 o - O lastSu 2 0 S', '1976 ma - Ap lastSu 2 1 D', '1976 ma - O lastSu 2 0 S')]
lines += [f'Z SystemV/{n} -{h} SystemV {n}' for n, h in (('AST4ADT', 4), ('EST5EDT', 5), ('CST6CDT', 6), ('MST7MDT', 7), ('PST8PDT', 8), ('YST9YDT', 9))]
parts = ['']
for l in lines:
    if len(parts[-1]) + len(l) > 6000: parts.append('')
    parts[-1] += l + '\\n'
print(f'''/// The world's time zones: `tzdata.zi` of the time zone database, version {version}, without its comments and with ICU's own names. It
/// is in the public domain (https://www.iana.org/time-zones), and `man zic` has its form. tests/zones/table.py writes this file.
namespace zone

pub const VERSION: str = "{version}"

priv const RULES: [str; {len(parts)}] = [''')
for p in parts: print(f'    "{p}",')
print(']')
