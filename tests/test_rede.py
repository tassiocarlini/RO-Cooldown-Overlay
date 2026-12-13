"""Leitura do tempo dos buffs pela rede (sem socket: só o processamento dos bytes)."""

import struct

import pytest

from rocd import rede as R

EU, OUTRO = 1910257, 1272133


def p983(efst, aid, liga, total_ms, resta_ms):
    return struct.pack("<HHIBII3i", 0x0983, efst, aid, liga, total_ms, resta_ms, 0, 0, 0)


def p43f(efst, aid, liga, resta_ms):
    return struct.pack("<HHIBI3i", 0x043F, efst, aid, liga, resta_ms, 0, 0, 0)


def p196(efst, aid, liga):
    return struct.pack("<HHIB", 0x0196, efst, aid, liga)


@pytest.fixture
def rd(monkeypatch):
    monkeypatch.setattr(R, "eh_admin", lambda: True)
    x = R.Rede()
    x.ligada = True
    x.servidores = {("172.65.225.187", 22013): "192.168.1.81"}
    return x


def test_ler_buffs_acha_os_tres_pacotes_e_ignora_lixo():
    buf = (b"\x00" * 5 + b"\x83\x09" + b"\xff" * 30 + p983(156, EU, 1, 1800000, 1799000)
           + b"\x12" + p43f(72, EU, 1, 10000) + p196(156, EU, 0))
    achados = [(e, a, l, t, r) for _f, e, a, l, t, r in R.ler_buffs(buf)]
    assert achados == [(156, EU, 1, 1800000, 1799000), (72, EU, 1, None, 10000),
                       (156, EU, 0, None, None)]


def test_ler_buffs_filtra_pelos_buffs_escolhidos():
    buf = p983(156, EU, 1, 1800000, 1800000) + p983(46, EU, 1, 500, 300)
    assert [x[1] for x in R.ler_buffs(buf, frozenset({156}))] == [156]


def test_so_o_seu_personagem_conta(rd):
    rd.aid, rd.filtro = EU, frozenset({156})
    rd.receber("172.65.225.187", 22013, p983(156, OUTRO, 1, 600000, 600000), 100.0)
    assert rd.buff({156}) is None
    rd.receber("172.65.225.187", 22013, p983(156, EU, 1, 1800000, 1790000), 101.0)
    quando, liga, total, fim = rd.buff({156})
    assert (quando, liga, total) == (101.0, 1, 1800.0)
    assert fim == pytest.approx(101.0 + 1790.0)


def test_pacote_partido_entre_dois_segmentos_e_lido_uma_vez(rd):
    rd.aid, rd.filtro = EU, frozenset({156})
    pk = p983(156, EU, 1, 1800000, 1800000)
    rd.receber("172.65.225.187", 22013, b"\x00" * 10 + pk[:12], 1.0)
    assert rd.buff({156}) is None
    rd.receber("172.65.225.187", 22013, pk[12:] + b"\x00" * 50, 2.0)
    assert rd.buff({156})[0] == 2.0
    rd.receber("172.65.225.187", 22013, b"\x00" * 10, 3.0)
    assert rd.buff({156})[0] == 2.0                 # a cauda não é lida de novo


def test_desligou(rd):
    rd.aid, rd.filtro = EU, frozenset({156})
    rd.receber("172.65.225.187", 22013, p983(156, EU, 1, 1800000, 1800000), 1.0)
    rd.receber("172.65.225.187", 22013, p196(156, EU, 0), 5.0)
    assert rd.buff({156}) == (5.0, 0, None, None)


def test_reconhece_o_personagem_pelo_buff_visto_na_tela(rd):
    rd.filtro = frozenset({156})
    rd.receber("172.65.225.187", 22013, p983(156, EU, 1, 1800000, 1800000), 10.0)
    rd.receber("172.65.225.187", 22013, p983(153, OUTRO, 1, 600000, 600000), 10.1)  # fora do filtro
    assert rd.confirmar_aid({156}, 10.4) == EU


def test_nao_chuta_se_dois_receberam_o_mesmo_buff(rd):
    rd.filtro = frozenset({156})
    rd.receber("172.65.225.187", 22013, p983(156, EU, 1, 1800000, 1800000), 10.0)
    rd.receber("172.65.225.187", 22013, p983(156, OUTRO, 1, 1800000, 1800000), 10.2)
    assert rd.confirmar_aid({156}, 10.4) is None


def test_buff_renovado_ja_na_tela_reconhece_com_dois_votos(rd):
    rd.filtro = frozenset({156})
    rd.receber("172.65.225.187", 22013, p983(156, EU, 1, 1800000, 1800000), 10.0)
    assert rd.confirmar_aid({156}, 10.5, forte=False) is None      # 1 voto só
    assert rd.confirmar_aid({156}, 10.8, forte=False) is None      # o mesmo pacote não vota 2x
    rd.receber("172.65.225.187", 22013, p983(156, EU, 1, 1800000, 1800000), 60.0)
    assert rd.confirmar_aid({156}, 60.3, forte=False) == EU


def test_voto_de_outro_jogador_atrasa_o_reconhecimento(rd):
    rd.filtro = frozenset({156})
    rd.receber("172.65.225.187", 22013, p983(156, OUTRO, 1, 1800000, 1800000), 5.0)
    rd.confirmar_aid({156}, 5.2, forte=False)                      # outro ganhou 1 voto
    rd.receber("172.65.225.187", 22013, p983(156, EU, 1, 1800000, 1800000), 10.0)
    assert rd.confirmar_aid({156}, 10.2) is None                   # 2 x 1: ainda não
    rd.receber("172.65.225.187", 22013, p983(156, EU, 1, 1800000, 1800000), 20.0)
    assert rd.confirmar_aid({156}, 20.2, forte=False) == EU        # 3 x 1


def test_tempo_recebido_antes_de_reconhecer_nao_se_perde(rd):
    rd.filtro = frozenset({156})
    rd.receber("172.65.225.187", 22013, p983(156, EU, 1, 1800000, 1800000), 10.0)
    assert rd.buff({156}) is None
    rd.definir_aid(EU)
    assert rd.buff({156})[:3] == (10.0, 1, 1800.0)


def test_aid_do_pacote_de_entrada_no_mapa(rd):
    chave = ("172.65.225.187", 22020)
    rd._novas.add(chave)
    rd.receber(*chave, struct.pack("<HI", 0x0283, EU) + b"\x00" * 20, 1.0)
    assert rd.aid == EU


def test_estados_do_aviso(rd, monkeypatch):
    rd._ult_entrada = 100.0
    assert rd.avaliar(101.0) == R.SEM_AID
    rd.aid = EU
    assert rd.avaliar(101.0) == R.OK
    assert rd.avaliar(120.0) == R.SEM_DADOS          # nada chegando, nada saindo
    rd._saidas = R.SAIDAS_MIN
    assert rd.avaliar(120.0) == R.BLOQUEADA          # sai para o servidor, nada volta: firewall
    monkeypatch.setattr(R, "eh_admin", lambda: False)
    assert rd.avaliar(101.0) == R.SEM_ADMIN
    rd.ligada = False
    assert rd.avaliar(101.0) == R.DESLIGADA


def test_regra_do_firewall_so_para_o_programa_e_os_servidores():
    cmd = R.comando_firewall(r"C:\x\RO.exe", {"172.65.225.187", "172.65.175.75"})
    assert "program=C:\\x\\RO.exe" in cmd and "remoteip=172.65.0.0/16" in cmd and "dir=in" in cmd
