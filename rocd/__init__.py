"""Código do RO Cooldown Overlay. Quem abre é o ro_cooldown_overlay.py (pasta de cima).

Módulos (cada um importa só dos que estão acima dele na lista):
  config        constantes, pastas de dados, PERFIL_PADRAO, VERSAO, numpy/cv2/sv_ttk, registrar()
  janelas       Windows: achar a janela do jogo (Jogo), estilos de janela, captura de tela
  visao         comparar imagens: semelhanca(), mapa_simbolo(), molduras
  desenho       paleta COR (mude aqui o visual), logo, ícones dos botões, abas
  ap            leitura do número de AP (dígitos da fonte do jogo)
  relogio       relógio do ícone de buff: quanto do buff já passou (buff já ativo ou renovado)
  consumiveis   lista de consumíveis com ícone de buff (Estimulante, poções, comidas)
  dados         Banco de skills (+ consumíveis), JSON, ler_tempo() / fmt_tempo()
  sites         DivinePride (API) e RagAssets (latam-tools)
  perfis        Perfis e importação de dados de versões antigas
  captura       CapturaAuto: acha um ícone de skill ou buff na tela
  seletores     SeletorSkill (busca pelo nome) e Seletor (marcar área na tela)
  sons          Sons (MCI do Windows) e download do MyInstants
  rede          Rede: tempo exato dos buffs pelos pacotes do servidor (só escuta; precisa de admin)
  overlay       Overlay: lê a tela, recargas, buffs, AP e desenha os ícones
  cronometro    Cronometro: contagem do recall numa janela própria, com botões de play/pausa e reiniciar
  ultimo_local  UltimoLocal: X no mini mapa onde você estava antes de teleportar
  atualizacao   atualização pelo GitHub
  aba_skills    métodos do Painel da aba Skills ofensivas (+ marcar ícones, Divine Pride)
  aba_buffs     métodos do Painel da aba Buffs (+ barra de AP)
  aba_rede      métodos do Painel da caixa "Tempo exato pela rede" (topo da aba Buffs)
  aba_sons      métodos do Painel da aba Sons
  aba_cronometro métodos do Painel da aba Utilidades (cronômetro, último local)
  aba_avancado  métodos do Painel da aba Avançado (+ atualizações)
  painel        Painel (janela principal): base, tema, perfis, aparência, status
  app           main()
"""
