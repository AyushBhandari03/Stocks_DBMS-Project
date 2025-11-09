-- Optional DBMS objects: trigger + stored procedures

DELIMITER //

-- Prevent negative wallet balance
CREATE TRIGGER IF NOT EXISTS prevent_negative_wallet
BEFORE UPDATE ON users
FOR EACH ROW
BEGIN
  IF NEW.wallet < 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Insufficient balance';
  END IF;
END //

-- Buy stocks: derive price from market_prices and update holdings + wallet + transaction
CREATE PROCEDURE IF NOT EXISTS sp_buy_stock(
  IN p_user_id VARCHAR(50),
  IN p_portfolio_id VARCHAR(50),
  IN p_stock_symbol VARCHAR(10),
  IN p_quantity INT
)
BEGIN
  DECLARE v_price DECIMAL(10,4);
  DECLARE v_cost DECIMAL(15,4);
  DECLARE v_wallet DECIMAL(15,2);
  DECLARE v_holding_id VARCHAR(50);
  DECLARE v_qty INT;
  DECLARE v_avg DECIMAL(10,4);

  -- Current price
  SELECT current_price INTO v_price FROM market_prices WHERE stock_symbol = p_stock_symbol;
  IF v_price IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'No price available';
  END IF;

  SET v_cost = v_price * p_quantity;

  -- Check wallet
  SELECT wallet INTO v_wallet FROM users WHERE user_id = p_user_id FOR UPDATE;
  IF v_wallet < v_cost THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Insufficient balance';
  END IF;

  -- Holding row FOR UPDATE
  SELECT holding_id, quantity, average_cost
    INTO v_holding_id, v_qty, v_avg
  FROM user_holdings
  WHERE user_id = p_user_id AND portfolio_id = p_portfolio_id AND stock_symbol = p_stock_symbol
  FOR UPDATE;

  IF v_holding_id IS NULL THEN
    SET v_holding_id = REPLACE(UUID(), '-', '');
    INSERT INTO user_holdings (holding_id, user_id, portfolio_id, stock_symbol, quantity, average_cost)
    VALUES (v_holding_id, p_user_id, p_portfolio_id, p_stock_symbol, p_quantity, v_price);
  ELSE
    SET v_qty = v_qty + p_quantity;
    SET v_avg = (v_avg * (v_qty - p_quantity) + v_price * p_quantity) / v_qty;
    UPDATE user_holdings SET quantity = v_qty, average_cost = v_avg WHERE holding_id = v_holding_id;
  END IF;

  -- Deduct wallet
  UPDATE users SET wallet = wallet - v_cost WHERE user_id = p_user_id;

  -- Transaction record
  INSERT INTO user_transactions (transaction_id, user_id, stock_symbol, transaction_type, quantity, execution_price)
  VALUES (REPLACE(UUID(), '-', ''), p_user_id, p_stock_symbol, 'BUY', p_quantity, v_price);
END //

-- Sell stocks: derive price from market_prices
CREATE PROCEDURE IF NOT EXISTS sp_sell_stock(
  IN p_user_id VARCHAR(50),
  IN p_portfolio_id VARCHAR(50),
  IN p_stock_symbol VARCHAR(10),
  IN p_quantity INT
)
BEGIN
  DECLARE v_price DECIMAL(10,4);
  DECLARE v_proceeds DECIMAL(15,4);
  DECLARE v_holding_id VARCHAR(50);
  DECLARE v_qty INT;

  -- Current price
  SELECT current_price INTO v_price FROM market_prices WHERE stock_symbol = p_stock_symbol;
  IF v_price IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'No price available';
  END IF;

  -- Holding
  SELECT holding_id, quantity
    INTO v_holding_id, v_qty
  FROM user_holdings
  WHERE user_id = p_user_id AND portfolio_id = p_portfolio_id AND stock_symbol = p_stock_symbol
  FOR UPDATE;

  IF v_holding_id IS NULL OR v_qty < p_quantity THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Insufficient holdings';
  END IF;

  SET v_proceeds = v_price * p_quantity;

  -- Update holding
  SET v_qty = v_qty - p_quantity;
  IF v_qty = 0 THEN
    DELETE FROM user_holdings WHERE holding_id = v_holding_id;
  ELSE
    UPDATE user_holdings SET quantity = v_qty WHERE holding_id = v_holding_id;
  END IF;

  -- Credit wallet
  UPDATE users SET wallet = wallet + v_proceeds WHERE user_id = p_user_id;

  -- Transaction record
  INSERT INTO user_transactions (transaction_id, user_id, stock_symbol, transaction_type, quantity, execution_price)
  VALUES (REPLACE(UUID(), '-', ''), p_user_id, p_stock_symbol, 'SELL', p_quantity, v_price);
END //

DELIMITER ;
