"""Acesso à pasta content\\kit-server do Kitserver (sider) do PES 2021."""
import os
import re
import shutil
import time
from dataclasses import dataclass, field

BACKUP_DIR = '_backup_conversor'
MARCA_CRIADO = '.criado_pelo_conversor'
KITS_NOVOS = ('p1', 'p2', 'g1')  # uniformes oferecidos para um time sem nenhum no kit-server
# chaves do config.txt que apontam para outros .ftex da pasta do uniforme (as mesmas que o kserv.lua lê)
ARQUIVOS_NUMEROS = ('BackNumbersFile', 'ChestNumbersFile', 'LegNumbersFile', 'NameFontFile', 'NameFontFile_ex')
BOM = '﻿'


@dataclass
class Kit:
    pasta: str          # nome da subpasta (p1, p2, g1, ...)
    caminho: str        # caminho completo da subpasta
    kit_file: str       # valor de KitFile no config.txt
    em_uso: bool        # listado em order.ini / gk_order.ini
    novo: bool = False  # ainda não existe: a pasta é criada ao instalar
    gk: bool = None     # está no gk_order.ini (None = não está em nenhum order; decide pelo nome)

    @property
    def ftex(self):
        return os.path.join(self.caminho, self.kit_file + '.ftex')

    @property
    def goleiro(self):
        return self.gk if self.gk is not None else self.pasta.lower().startswith('g')

    @property
    def criado_pelo_conversor(self):
        return os.path.isfile(os.path.join(self.caminho, MARCA_CRIADO))

    @property
    def rotulo(self):
        tipo = 'goleiro' if self.goleiro else 'jogador'
        if self.novo:
            return f'{self.pasta}  —  novo ({tipo}), criado ao instalar'
        extra = '' if self.em_uso else ' (fora do order.ini)'
        return f'{self.pasta}  —  {self.kit_file}.ftex  ({tipo}){extra}'


@dataclass
class Time:
    id: int
    caminho_rel: str
    caminho: str
    existe: bool = True  # a pasta do time existe no kit-server
    kits: list = field(default_factory=list)

    @property
    def nome(self):
        return os.path.basename(self.caminho_rel)

    @property
    def liga(self):
        return os.path.dirname(self.caminho_rel)


def achar_kit_server(pasta):
    """Aceita a pasta do kit-server, a do sider ou a do jogo; devolve o caminho do kit-server ou None."""
    if not pasta or not os.path.isdir(pasta):
        return None
    candidatos = [pasta, os.path.join(pasta, 'kit-server'), os.path.join(pasta, 'content', 'kit-server')]
    try:
        for sub in os.listdir(pasta):
            candidatos.append(os.path.join(pasta, sub, 'content', 'kit-server'))
    except OSError:
        pass
    for c in candidatos:
        if os.path.isfile(os.path.join(c, 'map.txt')):
            return os.path.normpath(c)
    return None


def _ler_texto(caminho):
    with open(caminho, 'rb') as f:
        raw = f.read()
    for enc in ('utf-8-sig', 'cp1252'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode('utf-8', errors='replace')


def ler_config(caminho_config):
    cfg = {}
    for linha in _ler_texto(caminho_config).splitlines():
        linha = linha.split(';', 1)[0].strip()
        if '=' in linha:
            k, v = linha.split('=', 1)
            cfg[k.strip()] = v.strip()
    return cfg


def _ler_lista(caminho):
    if not os.path.isfile(caminho):
        return []
    return [l.strip() for l in _ler_texto(caminho).splitlines() if l.strip() and not l.strip().startswith(';')]


def _kits_da_pasta(caminho_time):
    if not os.path.isdir(caminho_time):
        return []
    jogador = set(_ler_lista(os.path.join(caminho_time, 'order.ini')))
    goleiro = set(_ler_lista(os.path.join(caminho_time, 'gk_order.ini')))
    kits = []
    for sub in sorted(os.listdir(caminho_time)):
        d = os.path.join(caminho_time, sub)
        cfg_path = os.path.join(d, 'config.txt')
        if sub == BACKUP_DIR or not os.path.isfile(cfg_path):
            continue
        kit_file = ler_config(cfg_path).get('KitFile', '').strip()
        if not kit_file:
            continue
        gk = True if sub in goleiro else False if sub in jogador else None
        kits.append(Kit(sub, d, kit_file, gk is not None, gk=gk))
    kits.sort(key=lambda k: (not k.em_uso, k.goleiro, k.pasta.lower()))
    return kits


def _kits_para_criar(t, kits):
    """p1, p2 e g1 que faltam. Só oferece se os uniformes desse tipo que o time já tem usam esses
    nomes padrão (pN / gN): num time com pastas tipo 'Corinthiansp12008' a ordem é outra e não se mexe."""
    novos = []
    for pasta in KITS_NOVOS:
        goleiro = pasta.startswith('g')
        do_tipo = [k for k in kits if k.goleiro == goleiro]
        if any(k.pasta.lower() == pasta for k in kits) or os.path.exists(os.path.join(t.caminho, pasta)):
            continue  # já existe (mesmo sem config.txt válido): não sobrescreve
        if all(re.fullmatch(r'[pg]\d+', k.pasta.lower()) for k in do_tipo):
            novos.append(Kit(pasta, os.path.join(t.caminho, pasta), f'u{t.id:04d}{pasta}', True, novo=True, gk=goleiro))
    return novos


def carregar_kits(t):
    """Uniformes do time e, no fim, os que dá para criar (p1, p2, g1 que faltam)."""
    kits = _kits_da_pasta(t.caminho)
    t.existe = os.path.isdir(t.caminho)
    kits += _kits_para_criar(t, kits)
    t.kits = kits
    return kits


def carregar_times(kit_server):
    """Todos os times do map.txt, inclusive os que ainda não têm pasta no kit-server (Time.existe = False)."""
    times = []
    vistos = set()
    for linha in _ler_texto(os.path.join(kit_server, 'map.txt')).splitlines():
        # mesma leitura do kserv.lua: ignora o comentário (#) e aceita linha sem a aspa final
        m = re.match(r'\s*(\d+)\s*,\s*"?([^"]*)', linha.split('#', 1)[0])
        if not m:
            continue
        rel = m.group(2).strip().replace('/', '\\').strip('\\')
        if not rel or rel.lower() in vistos:
            continue
        vistos.add(rel.lower())
        caminho = os.path.join(kit_server, *rel.split('\\'))
        times.append(Time(int(m.group(1)), rel, caminho, os.path.isdir(caminho)))
    times.sort(key=lambda t: (t.liga.lower(), t.nome.lower()))
    return times


# ---------- criar uniforme num time que não tem ----------
def achar_modelo(times, time_novo, pasta):
    """Uniforme de outro time para servir de modelo (config.txt e números).
    Prefere um time da mesma liga e a mesma pasta (p1 para p1); senão, qualquer uniforme do mesmo tipo."""
    goleiro = pasta.lower().startswith('g')
    liga = time_novo.liga.lower()
    outros = [t for t in times if t.existe and t is not time_novo]
    for grupo in ([t for t in outros if t.liga.lower() == liga], [t for t in outros if t.liga.lower() != liga]):
        reserva = None
        for t in grupo:
            for k in _kits_da_pasta(t.caminho):
                if k.goleiro != goleiro or not k.em_uso:
                    continue
                if k.pasta.lower() == pasta.lower():
                    return k
                reserva = reserva or k
        if reserva:
            return reserva
    return None


def _chave(linha):
    antes = linha.split(';', 1)[0]
    return antes.split('=', 1)[0].strip().lstrip(BOM) if '=' in antes else ''


def _trocar_valor(linha, valor):
    """Troca o valor de 'Chave=valor   ; comentário', mantendo o comentário e o fim de linha."""
    # [ \t] e não \s: com valor vazio ('Chave=\r\n') o \s engolia o fim de linha e o valor ia parar na linha de baixo
    m = re.match(r'([^=]*=[ \t]*)([^;\r\n]*?)([ \t]*(?:;[^\r\n]*)?)(\r?\n?)$', linha)
    return m.group(1) + valor + m.group(3) + m.group(4) if m else linha


def criar_kit(kit, modelo):
    """Cria a pasta do uniforme copiando o config.txt (e as fontes de número) do modelo.
    Não mexe no order.ini: chame registrar_kit depois de gravar o .ftex."""
    os.makedirs(kit.caminho, exist_ok=True)
    texto = _ler_texto(os.path.join(modelo.caminho, 'config.txt'))
    linhas = texto.splitlines(keepends=True)
    for i, linha in enumerate(linhas):
        chave = _chave(linha)
        if chave == 'KitFile':
            linhas[i] = _trocar_valor(linha, kit.kit_file)
        elif chave == 'KitFile_srm':  # a textura de material do modelo não combina com a camisa nova
            linhas[i] = _trocar_valor(linha, '')
    with open(os.path.join(kit.caminho, 'config.txt'), 'w', encoding='utf-8', newline='') as f:
        f.write(''.join(linhas))
    cfg = ler_config(os.path.join(modelo.caminho, 'config.txt'))
    for chave in ARQUIVOS_NUMEROS:
        nome = cfg.get(chave, '').strip().strip('"')
        origem = os.path.join(modelo.caminho, nome + '.ftex')
        destino = os.path.join(kit.caminho, nome + '.ftex')
        if nome and os.path.isfile(origem) and not os.path.exists(destino):
            shutil.copy2(origem, destino)
    with open(os.path.join(kit.caminho, MARCA_CRIADO), 'w', encoding='utf-8') as f:
        f.write(f'Uniforme criado pelo Conversor de Camisas.\nModelo: {modelo.caminho}\n')


def _arquivo_ordem(kit):
    return os.path.join(os.path.dirname(kit.caminho), 'gk_order.ini' if kit.goleiro else 'order.ini')


def _nome_na_linha(linha):
    return re.sub(r'[;#].*', '', linha.lstrip(BOM)).strip()


def _ler_ordem(caminho):
    if not os.path.isfile(caminho):
        return [], '\r\n'
    texto = _ler_texto(caminho)
    return texto.splitlines(keepends=True), ('\n' if '\n' in texto and '\r\n' not in texto else '\r\n')


def _gravar_ordem(caminho, linhas):
    with open(caminho, 'w', encoding='utf-8', newline='') as f:
        f.write(''.join(linhas))


def registrar_kit(kit):
    """Coloca o uniforme no order.ini / gk_order.ini, na parte padrão (antes de qualquer [seção]),
    em ordem: p1 antes de p2, porque a posição no arquivo decide qual é o 1º e o 2º uniforme."""
    caminho = _arquivo_ordem(kit)
    linhas, nl = _ler_ordem(caminho)
    fim = next((i for i, l in enumerate(linhas) if _nome_na_linha(l).startswith('[')), len(linhas))
    nomes = [_nome_na_linha(l).lower() for l in linhas[:fim]]
    pasta = kit.pasta.lower()
    if pasta in nomes:
        return
    pos = next((i for i, n in enumerate(nomes) if n in KITS_NOVOS and n > pasta), None)
    if pos is None:  # logo depois do último nome da parte padrão
        pos = max((i + 1 for i, n in enumerate(nomes) if n), default=0)
    if pos > 0 and not linhas[pos - 1].endswith('\n'):
        linhas[pos - 1] += nl
    linhas.insert(pos, kit.pasta + nl)
    _gravar_ordem(caminho, linhas)


def remover_kit_criado(kit):
    """Desfaz criar_kit + registrar_kit: apaga a pasta do uniforme e tira o nome do order.ini."""
    if not kit.criado_pelo_conversor:
        return False
    caminho = _arquivo_ordem(kit)
    linhas, _ = _ler_ordem(caminho)
    restantes = [l for l in linhas if _nome_na_linha(l).lower() != kit.pasta.lower()]
    if len(restantes) != len(linhas):
        _gravar_ordem(caminho, restantes)
    shutil.rmtree(kit.caminho)
    return True


# ---------- backup ----------
def fazer_backup(kit):
    """Copia o .ftex atual para a pasta de backup do time. Devolve o caminho ou None se não existia."""
    if not os.path.isfile(kit.ftex):
        return None
    pasta = os.path.join(os.path.dirname(kit.caminho), BACKUP_DIR, kit.pasta)
    os.makedirs(pasta, exist_ok=True)
    destino = os.path.join(pasta, f'{kit.kit_file}_{time.strftime("%Y%m%d-%H%M%S")}.ftex')
    shutil.copy2(kit.ftex, destino)
    return destino


def listar_backups(kit):
    pasta = os.path.join(os.path.dirname(kit.caminho), BACKUP_DIR, kit.pasta)
    if not os.path.isdir(pasta):
        return []
    arqs = [os.path.join(pasta, f) for f in os.listdir(pasta)
            if f.startswith(kit.kit_file + '_') and f.endswith('.ftex')]
    return sorted(arqs)


def restaurar_ultimo_backup(kit):
    backups = listar_backups(kit)
    if not backups:
        return None
    ultimo = backups[-1]
    shutil.copy2(ultimo, kit.ftex)
    os.remove(ultimo)
    return ultimo
