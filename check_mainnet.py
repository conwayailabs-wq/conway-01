import config
print('NETWORK:', config.NETWORK)
print('MAINNET_AUTOMATON_MODE:', getattr(config, 'MAINNET_AUTOMATON_MODE', False))
print('ALLOW_ONCHAIN_BROADCAST:', config.ALLOW_ONCHAIN_BROADCAST)
