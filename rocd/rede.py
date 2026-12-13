"""Rede: tempo exato dos buffs, lido dos pacotes que o servidor do jogo manda para o cliente.

Só escuta (socket "raw" do Windows, SIO_RCVALL): não envia nada, não mexe no jogo. Precisa do
programa aberto como administrador e de uma regra de entrada no Firewall do Windows (sem ela o
Windows só mostra o que SAI do PC).

O que é lido (e o resto é descartado sem guardar):
  1. só pacotes vindos dos servidores com que o cliente do jogo (a janela do overlay) conversa;
  2. desses, só os de mudança de estado (buff): 0x0983 (tempo total e restante), 0x043f
     (restante) e 0x0196 (liga/desliga);
  3. desses, só os buffs do perfil (filtro = IDs EFST) e só do seu personagem (AID).
O AID vem do pacote 0x0283 (ao entrar no mapa) ou de casar o buff que apareceu na tela com o
pacote que chegou no mesmo instante; fica salvo no perfil.
"""

import collections
import ctypes
import ctypes.wintypes as wt
import socket
import struct
import subprocess
import sys
import threading
import time
import traceback

from .config import registrar

# id -> (formato depois do id, tamanho total, tem tempo total?, tem tempo restante?)
PACOTES = {
    0x0983: ("<HIBII", 29, True, True),     # ZC_MSG_STATE_CHANGE3: tipo, aid, liga, total, resta
    0x043F: ("<HIBI", 25, False, True),     # ZC_MSG_STATE_CHANGE2: tipo, aid, liga, resta
    0x0196: ("<HIB", 9, False, False),      # ZC_MSG_STATE_CHANGE: tipo, aid, liga
}
_ASSIN = {struct.pack("<H", k): k for k in PACOTES}
ZC_AID = b"\x83\x02"                        # 0x0283: o servidor diz o seu AID ao entrar no mapa
MAX_EFST = 3000
UM_DIA_MS = 24 * 3600 * 1000
CAUDA = 40                                  # bytes guardados do segmento anterior (pacote partido)
RCVALL_IPLEVEL = 3                          # só pacotes deste PC (não da rede toda)
REGRA_FIREWALL = "RO Cooldown Overlay - tempos pela rede"

# Estados (texto do painel em ESTADOS)
DESLIGADA, SEM_ADMIN, SEM_JOGO, BLOQUEADA, SEM_DADOS, SEM_AID, OK, ERRO = (
    "desligada", "sem_admin", "sem_jogo", "bloqueada", "sem_dados", "sem_aid", "ok", "erro")
ESTADOS = {
    DESLIGADA: ("Desligada", "neutro", "A leitura pela rede está desligada."),
    SEM_ADMIN: ("Precisa de administrador", "erro",
                "O Windows só deixa ler a rede com o programa aberto como administrador. "
                "Clique em \"Abrir como administrador\"."),
    SEM_JOGO: ("Esperando o jogo", "alerta",
               "Inicie o overlay com o jogo aberto e logado no personagem."),
    BLOQUEADA: ("Firewall bloqueando", "erro",
                "Os pacotes do jogo não estão chegando no programa: o Firewall do Windows está "
                "bloqueando. Clique em \"Liberar no firewall\"."),
    SEM_DADOS: ("Nada chegando", "alerta",
                "O jogo está aberto, mas nada chegou dele pela rede ainda. Ande ou use uma skill."),
    SEM_AID: ("Reconhecendo personagem", "alerta",
              "Use (ou renove) um dos buffs da lista: o programa reconhece o seu personagem "
              "quando o buff aparece na tela e no pacote ao mesmo tempo. Trocar de mapa também "
              "resolve."),
    OK: ("Lendo pela rede ✓", "ok", "Tempo dos buffs vindo direto do servidor do jogo."),
    ERRO: ("Erro na leitura", "erro", "Veja o erro.log na Pasta de dados."),
}

# Sem pacote vindo do servidor por este tempo (mas saindo para ele) = firewall bloqueando
SEM_ENTRADA_S = 8.0
SAIDAS_MIN = 15
# Buff que apareceu na tela casa com o pacote que chegou até este tempo antes/depois
JANELA_AID = (3.0, 1.0)


def eh_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def pid_da_janela(hwnd):
    if not hwnd:
        return None
    pid = wt.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
    return pid.value or None


def conexoes_tcp(pid):
    """{(ip_remoto, porta_remota): ip_local} das conexões TCP abertas do processo."""
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                         creationflags=0x08000000).stdout
    res = {}
    for linha in out.splitlines():
        p = linha.split()
        if len(p) == 5 and p[0] == "TCP" and p[3] == "ESTABLISHED" and p[4] == str(pid):
            loc, (rip, rport) = p[1].rsplit(":", 1)[0], p[2].rsplit(":", 1)
            if not rip.startswith("127.") and not loc.startswith("127."):
                res[(rip, int(rport))] = loc
    return res


def ler_buffs(buf, filtro=None):
    """Pacotes de buff em buf: [(pos_fim, efst, aid, liga, total_ms|None, resta_ms|None)].

    Procura a assinatura de cada pacote e confere se os campos fazem sentido (o fluxo pode
    começar no meio de um pacote). filtro: só esses IDs EFST (None = todos)."""
    achados = []
    for assin, pid in _ASSIN.items():
        fmt, tam, tem_total, tem_resta = PACOTES[pid]
        i = buf.find(assin)
        while i != -1 and i + tam <= len(buf):
            v = struct.unpack_from(fmt, buf, i + 2)
            efst, aid, liga = v[0], v[1], v[2]
            total = v[3] if tem_total else None
            resta = v[-1] if tem_resta else None
            ok = liga in (0, 1) and 0 < efst < MAX_EFST and aid > 0
            if ok and total is not None:
                ok = total <= UM_DIA_MS and resta <= max(total, 9999)
            elif ok and resta is not None:
                ok = resta <= UM_DIA_MS or resta == 0xFFFFFFFF
            if ok and (filtro is None or efst in filtro):
                achados.append((i + tam, efst, aid, liga, total, resta))
            i = buf.find(assin, i + 1)
    achados.sort()
    return achados


def comando_firewall(programa, ips):
    """Regra de entrada só para este programa e só vinda das redes (/16) dos servidores do jogo."""
    redes = sorted({".".join(ip.split(".")[:2]) + ".0.0/16" for ip in ips})
    return ["netsh", "advfirewall", "firewall", "add", "rule", f"name={REGRA_FIREWALL}",
            "dir=in", "action=allow", f"program={programa}", f"remoteip={','.join(redes)}",
            "enable=yes"]


def tem_regra_firewall():
    r = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule",
                        f"name={REGRA_FIREWALL}"], capture_output=True, text=True,
                       creationflags=0x08000000)
    return r.returncode == 0


def liberar_firewall(ips):
    """Cria a regra (precisa de administrador). Devolve (ok, mensagem)."""
    if not ips:
        return False, "Nenhum servidor do jogo conhecido ainda: inicie o overlay com o jogo logado."
    subprocess.run(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={REGRA_FIREWALL}"],
                   capture_output=True, creationflags=0x08000000)
    r = subprocess.run(comando_firewall(sys.executable, ips), capture_output=True, text=True,
                       creationflags=0x08000000)
    if r.returncode != 0:
        return False, (r.stdout or r.stderr).strip() or "O Windows não aceitou a regra."
    return True, "Regra criada no firewall."


def reabrir_como_admin():
    """Abre o programa de novo pedindo administrador (janela do Windows). True se abriu."""
    if getattr(sys, "frozen", False):
        exe, args = sys.executable, ""
    else:
        exe = sys.executable.replace("python.exe", "pythonw.exe")
        args = f'"{sys.argv[0]}"'
    r = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 1)
    return r > 32


class Rede:
    """Escuta em segundo plano. O overlay informa a janela do jogo, o filtro de buffs e o AID;
    lê o resultado com buff()."""

    def __init__(self):
        self.ligada = False
        self.hwnd = None
        self.filtro = frozenset()
        self.aid = None                   # seu personagem
        self.estado = DESLIGADA
        self.servidores = {}              # (ip, porta) -> ip local
        self._ips = set()                 # bytes dos IPs dos servidores (descarte rápido)
        self._eventos = {}                # (aid, efst) -> (quando, liga, total_s, fim)
        self._candidatos = collections.deque(maxlen=200)   # (quando, aid, efst) sem AID ainda
        self._votos = collections.Counter()  # aid -> votos para "este é você"
        self._votados = set()             # candidatos que já votaram
        self._caudas = {}
        self._novas = set()               # conexões que começaram com a escuta ligada
        self._ult_entrada = 0.0
        self._saidas = 0
        self._desde = 0.0
        self._erro_ate = 0.0
        self._lock = threading.Lock()
        self._thread = None

    # ---- usado pelo overlay / painel

    def ligar(self, sim):
        self.ligada = bool(sim)
        if not sim:
            self.estado = DESLIGADA
        elif self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def buff(self, ids):
        """Último evento do seu personagem para algum destes IDs EFST: (quando, liga, total_s, fim)
        (fim/total_s = None se o pacote não trouxe tempo). None se nada chegou."""
        aid = self.aid
        if not aid:
            return None
        with self._lock:
            evs = [self._eventos[(aid, i)] for i in ids if (aid, i) in self._eventos]
        return max(evs) if evs else None

    def confirmar_aid(self, ids, quando, forte=True):
        """O buff (ids) está na tela em `quando`. Quem recebeu esse buff pela rede logo antes
        ganha voto: forte = o buff acabou de aparecer na tela (2 votos), fraco = já estava lá
        (renovado: 1 voto). Com 2 votos de vantagem é você. Só vota se um único personagem recebeu
        o buff no instante (dois ao mesmo tempo = não dá para saber). Devolve o AID ou None."""
        if self.aid:
            return self.aid
        antes, depois = JANELA_AID
        ate = quando + (depois if forte else 0.0)
        with self._lock:
            cands = [c for c in self._candidatos
                     if c[2] in ids and quando - antes <= c[0] <= ate and c not in self._votados]
            aids = {c[1] for c in cands}
            if len(aids) != 1:
                return None
            aid = aids.pop()
            self._votados.update(cands)
            self._votos[aid] += 2 if forte else 1
            outros = sum(v for a, v in self._votos.items() if a != aid)
            ganhou = self._votos[aid] >= 2 + outros
        if ganhou:
            self.definir_aid(aid)
        return self.aid

    def definir_aid(self, aid):
        with self._lock:
            self.aid = aid or None
            self._votos.clear()
            self._votados.clear()
        if aid:
            registrar(f"Rede: personagem reconhecido (AID {aid}).")

    # ---- processamento (sem socket: testável)

    def receber(self, src, sport, dados, agora):
        """Dados TCP vindos do servidor (src, sport)."""
        self._ult_entrada = agora
        chave = (src, sport)
        cauda = self._caudas.get(chave, b"")
        if chave in self._novas:              # 1º pacote de uma conexão nova: 0x0283 = seu AID
            self._novas.discard(chave)
            if dados[:2] == ZC_AID and len(dados) >= 6:
                self.definir_aid(struct.unpack_from("<I", dados, 2)[0])
        juntos = cauda + dados
        filtro = self.filtro
        for fim, efst, aid, liga, total, resta in ler_buffs(juntos, filtro):
            if fim <= len(cauda):
                continue                      # já lido no segmento anterior
            if self.aid is not None and aid != self.aid:
                continue                      # buff de outro jogador
            sem_tempo = resta is None or resta == 0xFFFFFFFF or (total == 0 and resta == 0)
            fim_s = None if (sem_tempo or not liga) else agora + resta / 1000
            total_s = total / 1000 if (total and liga) else None
            # sem personagem ainda: guarda de todos (só os buffs da lista) para não perder o tempo
            # do buff que já está ativo quando o personagem for reconhecido
            with self._lock:
                self._eventos[(aid, efst)] = (agora, liga, total_s, fim_s)
                if self.aid is None and liga:
                    self._candidatos.append((agora, aid, efst))
                if len(self._eventos) > 3000:
                    for k, _ in sorted(self._eventos.items(), key=lambda kv: kv[1])[:1000]:
                        del self._eventos[k]
            if self.aid is None and liga:
                registrar(f"Rede: buff {efst} ligou no AID {aid} (personagem ainda não reconhecido).",
                          chave_rep=f"rede_{efst}_{aid}", intervalo=30.0)
        self._caudas[chave] = juntos[-CAUDA:]

    def saiu(self, agora):
        self._saidas += 1

    def avaliar(self, agora):
        """Estado da escuta para o painel."""
        if not self.ligada:
            return DESLIGADA
        if not eh_admin():
            return SEM_ADMIN
        if not self.servidores:
            return SEM_JOGO
        if agora < self._erro_ate:
            return ERRO
        if agora - self._ult_entrada > SEM_ENTRADA_S:
            return BLOQUEADA if self._saidas >= SAIDAS_MIN else SEM_DADOS
        return OK if self.aid else SEM_AID

    # ---- escuta

    def _atualizar_servidores(self, primeira):
        pid = pid_da_janela(self.hwnd)
        novos = conexoes_tcp(pid) if pid else {}
        if not primeira:
            self._novas |= set(novos) - set(self.servidores)
        if set(novos) != set(self.servidores):
            self._saidas = 0
        self.servidores = novos
        self._ips = {socket.inet_aton(ip) for ip, _ in novos}

    def _abrir(self, ip_local):
        s = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_IP)
        s.bind((ip_local, 0))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_HDRINCL, 1)
        try:
            s.ioctl(socket.SIO_RCVALL, RCVALL_IPLEVEL)
        except OSError:
            s.ioctl(socket.SIO_RCVALL, socket.RCVALL_ON)
        s.settimeout(0.5)
        return s

    def _loop(self):
        s, ip_sock, prox = None, None, 0.0
        primeira = True
        while True:
            agora = time.monotonic()
            try:
                if not self.ligada or not eh_admin():
                    if s:
                        s.close()
                        s, ip_sock = None, None
                    self.estado = self.avaliar(agora)
                    time.sleep(1.0)
                    continue
                if agora >= prox:                  # troca de mapa = servidor novo
                    self._atualizar_servidores(primeira)
                    primeira = False
                    prox = agora + 3.0
                    ip_local = next(iter(self.servidores.values()), None)
                    if ip_local != ip_sock:
                        if s:
                            s.close()
                        s = self._abrir(ip_local) if ip_local else None
                        ip_sock = ip_local
                        self._desde = agora
                    self.estado = self.avaliar(agora)
                if s is None:
                    time.sleep(0.5)
                    continue
                try:
                    pkt = s.recv(65535)
                except socket.timeout:
                    continue
                if len(pkt) < 40 or pkt[9] != 6:   # só TCP
                    continue
                agora = time.monotonic()
                if pkt[12:16] in self._ips:        # do servidor do jogo: o resto é descartado
                    ihl = (pkt[0] & 0x0F) * 4
                    sport = struct.unpack_from("!H", pkt, ihl)[0]
                    dados = pkt[ihl + (pkt[ihl + 12] >> 4) * 4:]
                    chave = (socket.inet_ntoa(pkt[12:16]), sport)
                    if dados and chave in self.servidores:
                        self.receber(chave[0], sport, dados, agora)
                elif pkt[16:20] in self._ips:
                    self.saiu(agora)
            except Exception:
                registrar("Erro na leitura pela rede:\n" + traceback.format_exc(),
                          chave_rep="rede")
                self._erro_ate = time.monotonic() + 10.0
                self.estado = ERRO
                if s:
                    s.close()
                s, ip_sock = None, None
                time.sleep(3.0)
