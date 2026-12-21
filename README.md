# HardwareArena

An open-source PC benchmarking and hardware analysis project focused on real-world gaming performance, FPS monitoring, hardware telemetry and community rankings. Built by a Brazilian university student passionate about software development and technology.

## O que faz

- Detecta CPU, GPU, RAM, discos, monitores e periféricos
- Benchmark sintético de CPU, GPU e RAM
- Captura de FPS real em jogos com PresentMon (ETW, sem injeção)
- Ranking entre PCs e bot opcional para Discord

## Baixar

Instalador e versão portátil ficam em [Releases](https://github.com/Uzikks/HardwareArena/releases). Windows 10/11 64 bits.

## Rodar pelo código

Instale o Python 3.12 (64 bits) e execute `INICIAR.bat`.

## Compilar

Execute `COMPILAR_TUDO.bat` (precisa do Inno Setup 6). Sem o instalador: `COMPILAR_TUDO.bat -SkipInstaller`.
Também dá para compilar pela aba **Actions** do GitHub.

## Testes

```
python -m unittest discover -s tests -v
```

## Créditos

- Criado por [Uzikks](https://github.com/Uzikks) (YziKKs)
- Coprodução: Claude (Anthropic)
- Captura de FPS: [PresentMon](https://github.com/GameTechDev/PresentMon) (Intel, licença MIT)
